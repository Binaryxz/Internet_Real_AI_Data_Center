"""O start.sh encerra o motor antigo antes dos modelos: um vigia que religa não pode deixar órfãos."""
import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

START = Path(__file__).resolve().parents[1] / "deploy/orbit/start.sh"


def vivos(marca):
    return subprocess.run(["pgrep", "-f", marca], capture_output=True, text=True).stdout.split()


def test_encerra_motor_que_religa_modelos(tmp_path):
    marca = f"bxteste{os.getpid()}"
    fn = re.search(r"^encerra_modelos\(\) \{.*?^\}", START.read_text(), re.S | re.M).group()
    # nomes próprios deste teste: nunca mexe em processo de verdade da máquina
    fn = fn.replace("deploy/orbit/motor.py", f"{marca}/motor.py").replace("coli serve", f"{marca}/coli serve").replace("ollama serve", f"{marca}/ollama").replace("-x qwen36", f"-x {marca[:15]}")
    d = tmp_path / marca
    d.mkdir()
    (d / "coli").write_text("import time\ntime.sleep(60)\n")
    (d / "motor.py").write_text(textwrap.dedent(f"""
        import signal, subprocess, sys, time
        signal.signal(signal.SIGTERM, lambda *a: None)  # como o servidor que espera os pedidos abertos
        p = None
        while True:
            if p is None or p.poll() is not None:
                p = subprocess.Popen([sys.executable, {str(d / 'coli')!r}, "serve"])
            time.sleep(0.02)
    """))
    m = subprocess.Popen([sys.executable, str(d / "motor.py")])
    try:
        t0 = time.time()
        while not vivos(f"{marca}/coli serve") and time.time() - t0 < 10:
            time.sleep(0.05)
        assert vivos(f"{marca}/coli serve")
        (tmp_path / "fn.sh").write_text(fn + "\nencerra_modelos\n")  # de arquivo: o padrão não pode estar no próprio comando
        assert subprocess.run(["bash", str(tmp_path / "fn.sh")], timeout=20, check=False).returncode == 0
        m.wait(5)
        time.sleep(0.3)
        assert not vivos(f"{marca}/coli serve") and not vivos(f"{marca}/motor.py")
    finally:
        m.kill()
        subprocess.run(["pkill", "-9", "-f", f"{marca}/"], check=False)
