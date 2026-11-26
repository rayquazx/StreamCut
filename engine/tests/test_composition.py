import base64

import cv2
import numpy as np
import pytest

from .test_moments_api import analysed
from .test_analysis_pipeline import cfg_dir


def test_composition_round_trip(analysed, tmp_path):
    client, pid, _ = analysed
    route = f"/projects/{pid}/composition"
    moment = client.get(f"/projects/{pid}/moments").json()["moments"][0]
    mid = moment["id"]
    assert client.get(route).json()["frame"] == {"width": 1080, "height": 1920}

    logo = np.zeros((20, 40, 4), np.uint8)
    logo[:, :20] = [0, 0, 255, 255]
    path = tmp_path / "logo.png"
    path.write_bytes(cv2.imencode(".png", logo)[1].tobytes())
    asset = client.post(route + "/assets", json={"path": str(path), "kind": "banner"}).json()
    banner = asset["id"]
    assert client.get(route + "/assets/" + banner).content == path.read_bytes()

    clip = {"banner": {"x": 75, "y": 78}, "layout": "split", "platform": "reels"}
    response = client.patch(route, json={"default_banner_id": banner, "clips": {mid: clip}})
    assert response.status_code == 200
    frame = {"width": 800, "height": 600}
    assert client.patch(route, json={"frame": frame}).json()["clips"][mid]["layout"] == "split"
    assert client.get(route).json()["default_banner_id"] == banner
    for layout in ["split", "clean", "pip"]:
        response = client.post(route + "/preview", json={
            "moment_id": mid, "time": moment["peak"], "frame": frame,
            "clip": {**clip, "layout": layout}, "banner_id": banner,
        })
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview["warning"] and preview["zones"]
        assert preview["banner"]["x"] == 75
        image = base64.b64decode(preview["image"].split(",")[1])
        assert cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR).shape == (540, 720, 3)
    assert client.patch(route, json={"frame": {"width": 0, "height": 1920}}).status_code == 422
