"""Real ACE Music v1 Flash through the Studio operation path. Requires an exclusive GPU slot."""

import io
import json
import os
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.music.mlx.ace_music_v1_flash.construction import ace_music_mlx_backend
from studio.l3_interface_adapters.gateways.no_prompt_rewriter_gateway import NoPromptRewriterGateway
from studio.l4_frameworks_and_drivers.config import load_config
from studio.l4_frameworks_and_drivers.main import assemble_studio
from tests.support.fakes import FakeBackendGateway


@pytest.mark.live
def test_live_ace_music_returns_a_song_through_studio():
    base = os.environ.get("STUDIO_ACE_MUSIC_LIVE_URL")
    studio = server = thread = None
    if not base:
        pytest.importorskip("mlx.core")
        config = load_config(Path(__file__).resolve().parents[6] / "studio.toml")
        gateway = ace_music_mlx_backend(config)
        studio = assemble_studio(
            {"fake": FakeBackendGateway()},
            {"fake": NoPromptRewriterGateway()},
            "fake",
            ("fake",),
            music_backends={"ace_music_v1_flash": gateway},
            default_music_id="ace_music_v1_flash",
            visible_music_ids=("ace_music_v1_flash",),
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), studio.handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
    payload = {
        "backend": "ace_music_v1_flash",
        "style": "English, warm piano pop, clear expressive vocals, acoustic piano, rounded bass, light drums",
        "lyrics": "[Verse]\nMorning settles on the street\nEvery window keeps a beat",
        "seed": 42,
        "cot": "full",
        "steps": 8,
    }
    try:
        request = urllib.request.Request(
            base + "/api/v1/music/generate",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3600) as response:
            samples, rate = soundfile.read(io.BytesIO(response.read()), always_2d=True)
            owner = response.headers["X-Studio-Operation"]
        assert rate == 48000 and samples.shape[1] == 2 and len(samples) > 48000
        assert np.isfinite(samples).all() and np.sqrt(np.mean(samples**2)) > 0.001
        with urllib.request.urlopen(base + "/api/v1/operations/" + owner + "/metadata") as response:
            metadata = json.load(response)
        assert metadata["score"] and metadata["seed"] == 42 and not metadata["stub"]
        details = metadata["metadata"]
        assert details["engine"] == "ace-music-v1-flash" and details["precision"] == "MLX 4-bit"
        assert details["seconds"] > 1.0
    finally:
        if studio is not None:
            assert server is not None and thread is not None
            studio.shutdown()
            server.shutdown()
            thread.join()
            server.server_close()
