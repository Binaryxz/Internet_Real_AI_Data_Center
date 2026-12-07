import os

os.environ.setdefault("ABLIT_PAY_POLL", "0")  # nos testes o pagamento é conferido na hora, sem a rotina de fundo
os.environ.setdefault("ABLIT_BENCH_REFRESH", "0")  # nem busca na Artificial Analysis
