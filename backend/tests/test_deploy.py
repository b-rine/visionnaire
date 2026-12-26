import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "failure",
    [
        "startup",
        "homepage",
        "readiness",
        "rollback",
        "incompatible",
        "named",
        "unavailable",
        "silent",
        "http_error",
        "missing",
        "none",
    ],
)
def test_deploy_rolls_back_failed_release(tmp_path, failure):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / "deploy-production.sh"
    shutil.copy(Path(__file__).parents[2] / "scripts" / script.name, script)
    docker = tmp_path / "docker"
    docker.write_text("""#!/bin/bash
case "$*" in
  *"pull backend frontend") echo pull >> events ;;
  *"exec -T backend"*) echo exec >> events; exit 1 ;;
  "compose -f docker-compose.prod.yml run --rm --no-deps -T backend python -c"*)
    echo "check $IMAGE_TAG" >> events
    [[ $FAILURE != unavailable ]] || exit 1
    [[ $FAILURE != silent ]] || exit 0
    "$PYTHON" -c '
import io, json, os, sys
from unittest.mock import patch
from urllib.error import HTTPError
vectors = {"incompatible": {"size": 512}, "named": {"image": {"size": 768}}}
params = {"vectors": vectors.get(os.environ["FAILURE"], {"size": 768})}
body = json.dumps({"result": {"config": {"params": params}}})
with patch("urllib.request.urlopen", return_value=io.StringIO(body)) as get:
    status = {"missing": 404, "http_error": 503}.get(os.environ["FAILURE"])
    if status:
        get.side_effect = HTTPError("http://qdrant:6333/collections/photos", status, "error", {}, None)
    exec(sys.argv[1])
    get.assert_called_once_with("http://qdrant:6333/collections/photos", timeout=5)
' "${!#}" ;;
  *"up -d"*"qdrant") echo recreate >> events; touch replaced ;;
  login*) cat >/dev/null ;;
  *"ps -q qdrant") [[ $FAILURE == missing && ! -f replaced ]] || echo container ;;
  *Config.Image*) echo qdrant/qdrant:v1.18.3 ;;
  *State.Health.Status*) echo healthy >> events; echo healthy ;;
  *"ps -q"*) echo container ;;
  inspect*) echo previous ;;
  *"up -d --remove-orphans")
    echo up >> events
    echo "$IMAGE_TAG" >> starts
    [[ $FAILURE != rollback ]] || exit 1
    [[ $FAILURE != startup || $IMAGE_TAG == rollback ]] ;;
esac
""")
    curl = tmp_path / "curl"
    curl.write_text("""#!/bin/bash
if [[ $(tail -1 starts) == release ]]; then
  case "$FAILURE:${!#}" in
    homepage:https://example.invalid/|readiness:*/api/health/ready) exit 1 ;;
  esac
fi
""")
    docker.chmod(0o700)
    curl.chmod(0o700)
    result = subprocess.run(
        ["bash", script],
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "GHCR_USER": "test",
            "GHCR_PAT": "test",
            "IMAGE_TAG": "release",
            "PUBLIC_URL": "https://example.invalid",
            "FAILURE": failure,
            "PYTHON": sys.executable,
        },
        capture_output=True,
        text=True,
        timeout=5,
    )
    events = (tmp_path / "events").read_text().splitlines()
    expected = ["pull"]
    if failure == "missing":
        expected.append("recreate")
    expected.extend(["healthy", "check release"])
    tag = tmp_path / ".deployed-image-tag"
    if failure in ("incompatible", "named", "unavailable", "silent", "http_error"):
        assert events == expected
        assert result.returncode == 1
        if failure in ("incompatible", "named"):
            assert "Incompatible" in result.stderr
        else:
            assert "Could not check" in result.stderr
        assert "restoring previous images" not in result.stderr
        assert not tag.exists()
        assert not (tmp_path / "replaced").exists()
        assert not (tmp_path / "starts").exists()
        return
    starts = (tmp_path / "starts").read_text().splitlines()
    assert events == expected + ["up"] * len(starts)
    if failure in ("none", "missing"):
        assert result.returncode == 0
        assert starts == ["release"]
        assert tag.read_text().strip() == "release"
    else:
        assert result.returncode == 1
        assert starts == ["release", "rollback"]
        if failure == "rollback":
            assert "Automatic rollback failed" in result.stderr
        else:
            assert "Automatic rollback failed" not in result.stderr
        assert not tag.exists()


def test_backend_image_prepares_local_volume_before_switching_user():
    dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text()
    assert (
        "install -d -o appuser -g appuser /data/photos"
        in dockerfile.split("USER appuser")[0]
    )
