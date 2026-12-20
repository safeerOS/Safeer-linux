"""CodeRabbit kos 16 (vrata): tools/vrata_veje.sh ob napaki gita ne sme javiti OK.

Brez omrezja: zacasen lokalni repozitorij z oddaljenim na lokalni poti (file://) ali nedosegljivim.
"""
import os
import subprocess
from pathlib import Path

SKRIPTA = Path(__file__).resolve().parent.parent / "tools" / "vrata_veje.sh"


def _okolje(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(tmp_path), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    return env


def _git(cwd, env, *a):
    subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True)


def _repo(tmp_path, env, oddaljeni):
    r = tmp_path / "delo"
    r.mkdir()
    _git(r, env, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("a\n")
    _git(r, env, "add", "a.txt")
    _git(r, env, "commit", "-qm", "zacetek")
    _git(r, env, "remote", "add", "origin", oddaljeni)
    return r


def _vrata(r, env):
    return subprocess.run(["bash", str(SKRIPTA)], cwd=r, env=env, capture_output=True,
                          text=True, timeout=60)


def test_nedosegljiv_oddaljeni_ustavi_vrata(tmp_path):
    env = _okolje(tmp_path)
    r = _repo(tmp_path, env, "file://" + str(tmp_path / "ni-ga"))
    p = _vrata(r, env)
    assert p.returncode != 0, p.stdout + p.stderr
    assert "VRATA VEJE: OK" not in p.stdout


def test_uspesen_pregled_brez_manjkajocih_je_ok(tmp_path):
    env = _okolje(tmp_path)
    gol = tmp_path / "gol.git"
    _git(tmp_path, env, "init", "-q", "--bare", str(gol))
    r = _repo(tmp_path, env, "file://" + str(gol))
    _git(r, env, "push", "-q", "origin", "main")
    p = _vrata(r, env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "VRATA VEJE: OK" in p.stdout


def test_manjkajoc_commit_z_druge_veje_ustavi(tmp_path):
    env = _okolje(tmp_path)
    gol = tmp_path / "gol.git"
    _git(tmp_path, env, "init", "-q", "--bare", str(gol))
    r = _repo(tmp_path, env, "file://" + str(gol))
    _git(r, env, "push", "-q", "origin", "main")
    _git(r, env, "checkout", "-qb", "druga")
    (r / "b.txt").write_text("b\n")
    _git(r, env, "add", "b.txt")
    _git(r, env, "commit", "-qm", "nova")
    _git(r, env, "push", "-q", "origin", "druga")
    _git(r, env, "checkout", "-q", "main")
    p = _vrata(r, env)
    assert p.returncode == 1, p.stdout + p.stderr
    assert "MANJKA" in p.stdout and "USTAVI" in p.stdout
