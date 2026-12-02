import json
import logging
import os
import re
import time
import uuid
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
_table = None
_clients = {}
KST = timezone(timedelta(hours=9))


def client(name):
    if name not in _clients:
        import boto3
        from botocore.config import Config
        _clients[name] = boto3.client(name, config=Config(
            connect_timeout=3, read_timeout=75,
            retries={'mode': 'standard', 'total_max_attempts': 2}))
    return _clients[name]


def jobs_table():
    import boto3
    return boto3.resource('dynamodb').Table(os.environ['JOBS_TABLE'])


def availability_table():
    global _table
    if _table is None:
        import boto3
        from botocore.config import Config
        config = Config(connect_timeout=1, read_timeout=2,
                        retries={"mode": "standard", "total_max_attempts": 2})
        _table = boto3.resource("dynamodb", config=config).Table(os.environ["TABLE_NAME"])
    return _table


def public_availability(table):
    response = table.get_item(Key={"ownerId": os.environ.get("OWNER_ID", "demo")},
                              ConsistentRead=True)
    item = response.get("Item")
    if not item or not isinstance(item.get("canAcceptNewRequests"), bool):
        raise ValueError("Availability is not configured")
    booked = date.fromisoformat(item["bookedUntil"])
    available = date.fromisoformat(item["nextAvailableDate"])
    if available <= booked:
        raise ValueError("Invalid availability dates")
    return {"demo": True, "freelancer": "샘플 프리랜서",
            "canAcceptNewRequests": item["canAcceptNewRequests"],
            "bookedUntil": booked.isoformat(),
            "nextAvailableDate": available.isoformat(),
            "timezone": "Asia/Seoul", "updatedAt": item["updatedAt"],
            "source": "Amazon DynamoDB", "observedAt": datetime.now(KST).isoformat()}


def run_job(job_id):
    from botocore.exceptions import ClientError
    from rag import answer_question
    table = jobs_table()
    try:
        claimed = table.update_item(
            Key={'jobId': job_id},
            UpdateExpression='SET #s = :running',
            ConditionExpression='#s = :pending',
            ExpressionAttributeNames={'#s': 'status'},
            ExpressionAttributeValues={':pending': 'pending', ':running': 'running'},
            ReturnValues='ALL_NEW')['Attributes']
    except ClientError as error:
        if error.response['Error']['Code'] == 'ConditionalCheckFailedException':
            return
        raise
    started = time.monotonic()
    try:
        result = answer_question(claimed['question'], client('bedrock-agent-runtime'),
                                 client('bedrock-runtime'),
                                 lambda: public_availability(availability_table()))
        stored = json.dumps(result, ensure_ascii=False)
        table.update_item(Key={'jobId': job_id},
                          UpdateExpression='SET #s = :done, #r = :result REMOVE question',
                          ExpressionAttributeNames={'#s': 'status', '#r': 'result'},
                          ExpressionAttributeValues={':done': 'done', ':result': stored})
        logger.info(json.dumps({'event': 'chat_done', 'jobId': job_id,
                                'elapsedMs': round((time.monotonic()-started)*1000),
                                'grounded': result['grounded'], 'sources': len(result['sources']),
                                'usage': result.get('usage', {})}))
    except Exception as error:
        logger.error(json.dumps({'event': 'chat_error', 'jobId': job_id,
                                 'errorType': type(error).__name__, 'error': str(error)[:1000]}))
        table.update_item(Key={'jobId': job_id},
                          UpdateExpression='SET #s = :failed REMOVE question',
                          ExpressionAttributeNames={'#s': 'status'},
                          ExpressionAttributeValues={':failed': 'failed'})


def submit_question(event):
    body = event.get('body', '')
    try:
        if event.get('isBase64Encoded'):
            import base64
            body = base64.b64decode(body, validate=True).decode('utf-8')
    except (ValueError, TypeError):
        return 400, {'message': '요청 형식을 확인해 주세요.'}
    if not isinstance(body, str) or len(body) > 6000:
        return 400, {'message': '질문은 600자 이내로 입력해 주세요.'}
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return 400, {'message': '요청 형식을 확인해 주세요.'}
    question = data.get('question') if isinstance(data, dict) else None
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 600:
        return 400, {'message': '질문은 1~600자로 입력해 주세요.'}
    until = os.environ.get('RAG_UNTIL')
    if until and datetime.now(KST) >= datetime.fromisoformat(until):
        return 503, {'message': '실습 운영 기간이 종료되었습니다.'}
    job_id = uuid.uuid4().hex
    table = jobs_table()
    table.put_item(Item={'jobId': job_id, 'status': 'pending', 'question': question.strip(),
                         'expiresAt': int(time.time()) + 86400},
                   ConditionExpression='attribute_not_exists(jobId)')
    try:
        client('lambda').invoke(FunctionName=os.environ['AWS_LAMBDA_FUNCTION_NAME'],
                                InvocationType='Event',
                                Payload=json.dumps({'task': 'answer', 'jobId': job_id}).encode('utf-8'))
    except Exception:
        table.update_item(Key={'jobId': job_id}, UpdateExpression='SET #s = :failed REMOVE question',
                          ExpressionAttributeNames={'#s': 'status'},
                          ExpressionAttributeValues={':failed': 'failed'})
        raise
    return 202, {'jobId': job_id, 'status': 'pending'}


def get_job(job_id):
    if not re.fullmatch(r'[0-9a-f]{32}', job_id):
        return 404, {'message': '답변을 찾을 수 없습니다.'}
    item = jobs_table().get_item(Key={'jobId': job_id}, ConsistentRead=True).get('Item')
    if not item or int(item['expiresAt']) <= time.time():
        return 404, {'message': '답변을 찾을 수 없습니다.'}
    status = item['status']
    if status == 'done':
        return 200, {'status': status, **json.loads(item['result'])}
    if status == 'failed':
        return 200, {'status': status, 'message': '답변을 생성하지 못했습니다. 잠시 후 다시 질문해 주세요.'}
    return 200, {'status': status}


def lambda_handler(event, context, table=None):
    if event.get('task') == 'answer' and 'requestContext' not in event:
        run_job(event['jobId'])
        return {'ok': True}
    request = event.get("requestContext", {})
    path = event.get("rawPath", "/")
    method = request.get("http", {}).get("method", "GET")
    request_id = getattr(context, "aws_request_id", request.get("requestId", "local"))
    content_type = "application/json; charset=utf-8"
    if method == 'POST' and path == '/chat':
        try:
            status, body = submit_question(event)
        except Exception as error:
            logger.error(json.dumps({'event': 'submit_error', 'errorType': type(error).__name__}))
            status, body = 503, {'message': '질문을 접수하지 못했습니다. 잠시 후 다시 시도해 주세요.'}
    elif method != "GET":
        status, body = 405, {"message": "GET 요청만 사용할 수 있습니다."}
    elif path == "/health":
        status, body = 200, {"status": "ok", "service": "freelancer-chatbot",
                             "stage": "week13", "message": "AWS 챗봇 API가 정상 실행 중입니다."}
    elif path == "/availability":
        try:
            body = public_availability(table if table is not None else availability_table())
            status = 200
        except Exception as error:
            logger.error(json.dumps({"event": "availability_error", "requestId": request_id,
                                     "errorType": type(error).__name__}))
            status, body = 503, {"message": "현재 일정을 확인할 수 없습니다. 잠시 후 다시 확인해 주세요."}
    elif path.startswith('/jobs/'):
        try:
            status, body = get_job(path.removeprefix('/jobs/'))
        except Exception as error:
            logger.error(json.dumps({'event': 'poll_error', 'errorType': type(error).__name__}))
            status, body = 503, {'message': '답변 상태를 확인하지 못했습니다.'}
    elif path.startswith('/sources/'):
        from rag import DOCUMENTS
        filename = path.removeprefix('/sources/')
        if filename not in DOCUMENTS:
            status, body = 404, {'message': '자료를 찾을 수 없습니다.'}
        else:
            response = client('s3').get_object(Bucket=os.environ['DOCS_BUCKET'], Key='documents/'+filename)
            content_type = 'text/plain; charset=utf-8'
            status, body = 200, response['Body'].read(65536).decode('utf-8')
    elif path == "/":
        status = 200
        content_type = "text/html; charset=utf-8"
        body = Path(__file__).with_name("index.html").read_text(encoding="utf-8")
    else:
        status, body = 404, {"message": "요청한 경로가 없습니다."}
    logger.info(json.dumps({"event": "request", "requestId": request_id,
                            "path": path, "method": method, "status": status}))
    headers = {"Content-Type": content_type, "Cache-Control": "no-store",
               "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
               "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"}
    if status == 405:
        headers["Allow"] = "GET"
    return {"statusCode": status, "headers": headers,
            "body": body if content_type.startswith("text/") else json.dumps(body, ensure_ascii=False)}

