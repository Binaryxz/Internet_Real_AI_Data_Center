"""Resposta em fluxo que fecha o gerador assim que a conexão acaba.

O Starlette só solta a referência e deixa o coletor de lixo fechar quando quiser; até lá o pedido abandonado continua no
modelo. Aqui o `finally` do gerador roda na hora em que o cliente desliga."""
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse


class Fluxo(StreamingResponse):
    def __init__(self, content, *a, **kw):
        self._gerador = content
        super().__init__(content, *a, **kw)

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await run_in_threadpool(self._fechar)

    def _fechar(self) -> None:
        try:
            self._gerador.close()
        except (AttributeError, ValueError):  # não é gerador, ou ainda está no meio de um passo
            pass
