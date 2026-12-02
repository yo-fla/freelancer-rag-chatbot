# 13주차 AWS 구성

확인일: 2026-12-02 / 리전: 서울 `ap-northeast-2`

| 서비스 | 설정 |
| --- | --- |
| S3 + CloudFront | 비공개 S3의 `web/index.html`을 OAC로 읽어 HTTPS 웹 화면 제공 |
| API Gateway | HTTP API, Lambda 프록시 2.0, `/chat`, `/jobs/*`, `/sources/*` 등 연결 |
| Lambda | Python 3.13, 256MB, 제한 시간 120초 |
| Bedrock Knowledge Bases | S3 `documents/`의 소개서와 FAQ 2개를 수집·분할·검색 |
| Titan Text Embeddings V2 | 1,024차원 임베딩 생성 |
| OpenSearch Serverless | Classic 벡터 검색 컬렉션, FAISS 인덱스, 실습용 이중화 비활성화 |
| Nova Lite | APAC 추론 프로필로 근거 기반 답변 생성, 최대 출력 768토큰 |
| DynamoDB | 일정과 FAQ 원본용 테이블, 질문 처리 상태용 별도 테이블 |
| IAM + CloudWatch | 서비스별 접근 권한 제한, 처리 시간과 오류 기록, 로그 7일 보관 |

## 처리 흐름

문서 준비: S3 → Bedrock Knowledge Bases에서 300토큰씩 분할(10% 중복) → Titan V2 → OpenSearch Serverless.

질문 처리: CloudFront → API Gateway → Lambda → Knowledge Bases 검색 → Nova Lite 답변 생성 → 답변과 출처 표시.
일정 질문은 DynamoDB를 직접 조회해 예약 종료일, 다음 시작 가능일과 조회 시각을 표시한다.

`POST /chat`은 작업 번호를 먼저 반환한다. 별도 Lambda 실행이 답변을 생성하고 웹 화면은 결과를 조회한다.
답변 작업은 중복 실행을 방지하며, 자동 재시도는 하지 않는다. 작업 데이터는 24시간 TTL로 정리한다.

## 환경 변수와 권한

Lambda 환경 변수: `TABLE_NAME`, `OWNER_ID`, `JOBS_TABLE`, `DOCS_BUCKET`, `KNOWLEDGE_BASE_ID`, `MODEL_ID`.

Lambda에는 해당 Knowledge Base 검색, Nova Lite 호출, 소개서·FAQ 원문 읽기, 작업 테이블 읽기·쓰기와 자기 함수 실행 권한을 부여했다.
기존 일정 조회 권한은 `demo` 항목으로 제한했다. S3는 암호화, HTTPS 사용, 버전 관리를 적용했다.
CloudFront는 `web/` 파일만 읽으며 원문 문서는 Lambda를 통해 제공한다.

## 실행 확인

제공 서비스, 견적, 의뢰 가능 일정, 등록되지 않은 환불 비율 질문 4개를 웹 화면에서 확인했다.
문서 질문에는 출처가 표시됐고, 환불 비율은 추측하지 않고 확인 불가로 안내했다.
단위 테스트 12개가 통과했다. 실행 결과와 오류 수정은 [DEBUGGING.md](DEBUGGING.md)를 참고한다.

현재 관리자 웹 화면과 FAQ 수정 후 S3 자동 반영 기능은 미구현이다.
OpenSearch Classic은 유휴 상태에서도 최소 용량 요금이 발생한다.
