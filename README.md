# 프리랜서 고객 안내 챗봇

소개서와 FAQ를 검색해 답변과 출처를 표시하고, DynamoDB에서 의뢰 가능 일정을 조회한다.
과제용 가상 문서와 일정을 사용한다.

[서비스 접속](https://d3mq8484kcs3nh.cloudfront.net/)

## 구성

- 웹: S3 + CloudFront
- API: API Gateway + Lambda, Python 3.13
- RAG: Bedrock Knowledge Bases + Titan Text Embeddings V2 + OpenSearch Serverless Classic + Nova Lite
- 일정과 답변 처리 상태: DynamoDB
- 권한과 로그: IAM + CloudWatch

## API

| 경로 | 기능 |
| --- | --- |
| `POST /chat` | 질문 접수, 답변 작업 번호 반환 |
| `GET /jobs/{id}` | 답변 준비 상태, 완성된 답변과 출처 조회 |
| `GET /sources/{name}` | 소개서 또는 FAQ 원문 조회 |
| `GET /availability` | 등록된 의뢰 일정 조회 |
| `GET /health` | 서버 상태 확인 |

문서에 없는 내용은 확인 불가로 안내한다. 질문 횟수 제한은 없으며, 질문 길이는 600자 이내다.
문서와 일정 수정은 현재 AWS 관리 콘솔에서 한다. 별도 관리자 웹 화면은 아직 구현하지 않았다.

## 실행 확인

```powershell
python -m unittest discover -s tests -v
python scripts/package.py
```

단위 테스트는 Python 기본 라이브러리로 실행한다. 배포 ZIP에는 Lambda 코드와 웹 화면을 포함한다.
AWS 구성은 [SETUP.md](SETUP.md), 오류 수정 기록은 [DEBUGGING.md](DEBUGGING.md)에 정리했다.
