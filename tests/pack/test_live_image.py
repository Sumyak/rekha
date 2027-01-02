"""The image that the live site runs (R140), for real, on both back ends: `make try-image` builds it, and does with it
what a host does. Needs Docker and the network."""

from __future__ import annotations

import os
import re
import subprocess
import uuid
from pathlib import Path

import pytest

from rekha.render import render
from tests.pack.conftest import compose_down, make_setup, run, sample_folder_name, write_profile
from tests.pack.test_node_pack import rendered_to

pytestmark = pytest.mark.sample


def built_behind_a_proxy(repo: Path) -> str:
    """Where only this computer's own proxy reaches the network (a cloud session), a build inside Docker doesn't: the
    repo's Dockerfile, with the proxy and its certificate in every stage but the last. Else nothing: `make` builds."""
    proxy, bundle = os.environ.get("HTTPS_PROXY", ""), os.environ.get("SSL_CERT_FILE", "")
    if not re.match(r"https?://(127\.0\.0\.1|localhost)\b", proxy) or not bundle:
        return ""
    known = f"HTTPS_PROXY={proxy} NODE_EXTRA_CA_CERTS=/ca NPM_CONFIG_CAFILE=/ca SSL_CERT_FILE=/ca"
    text = (repo / "Dockerfile").read_text()
    *stages, last = re.split(r"(?m)^(?=FROM )", text)
    added = f"\nCOPY --from=certificates {Path(bundle).name} /ca\nENV {known}"
    stages = [re.sub(r"(?m)^FROM .*$", lambda m: m[0] + ("" if "/uv:" in m[0] else added), stage) for stage in stages]
    image = f"rekha-live-{uuid.uuid4().hex[:8]}"
    (repo / "proxy.Dockerfile").write_text("".join([*stages, last]))
    build = ["docker", "build", "--network", "host", "--build-context", f"certificates={Path(bundle).parent}"]
    subprocess.run([*build, "-f", repo / "proxy.Dockerfile", "-t", image, repo], check=True)
    return image


@pytest.mark.parametrize("profile", ["django", "node"])
def test_the_image_does_what_a_host_asks_of_it(tmp_path, profile):
    repo = tmp_path / sample_folder_name(f"live-{profile}")
    if profile == "django":
        render(write_profile(repo / ".rekha/profile.json", "full-high"), repo)
    else:
        rendered_to(repo, "regulated-high")
    assert run(repo, "git", "init", "-q", "-b", "main").returncode == 0
    image = ""
    try:
        make_setup(repo)
        image = built_behind_a_proxy(repo)
        done = run(repo, "make", "try-image", env={"IMAGE": image})
    finally:
        compose_down(repo)
        if image:
            subprocess.run(["docker", "image", "rm", "--force", image], check=False, capture_output=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("ok  ") >= 17 and "The image works" in done.stdout, done.stdout
