import json
from pathlib import Path
from struct import pack, unpack

ROOT = Path(__file__).resolve().parents[1]
FEATURES = {
    "air_temperature_k": "Air temperature [K]",
    "process_temperature_k": "Process temperature [K]",
    "rotational_speed_rpm": "Rotational speed [rpm]",
    "torque_nm": "Torque [Nm]",
    "tool_wear_min": "Tool wear [min]",
}


def load_artifact(name):
    return json.loads((ROOT / "artifacts" / name).read_text(encoding="utf-8"))


def score(model, features):
    """Match scikit-learn splits with float32 inputs."""
    nodes = model["nodes"]
    index = 0
    while "score" not in nodes[index]:
        node = nodes[index]
        value = unpack("f", pack("f", features[model["features"][node["feature"]]]))[0]
        index = node["left"] if value <= node["threshold"] else node["right"]
    return nodes[index]["score"]
