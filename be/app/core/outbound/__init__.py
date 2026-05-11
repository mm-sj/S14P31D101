"""BE 가 외부 대상(1호기 / 2호기 / FE 대시보드)에 능동적으로 메시지를 보낼 때
사용하는 outgoing 채널 모음.

각 모듈은 의도(intent) 기반의 고수준 API 를 제공하고, 내부적으로는
`app.core.jetson_bridge` 및 `app.api.ws` 의 저수준 WS broadcast 를 호출한다.

들어오는(incoming) REST 요청은 `app.api.*` 라우터에서 처리한다.
"""
