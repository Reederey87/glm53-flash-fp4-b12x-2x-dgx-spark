"""Local COCO128 image smoke. Keep the pinned archive and generated captions out of Git."""

import argparse
import base64
import hashlib
import json
import re
from collections import Counter
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from flare_vision_smoke import (
    CHAT,
    MODEL,
    TEMPERATURE,
    contract,
    image_part,
    request,
    require,
    summarize,
)

ARCHIVE = "61e5e3028863d8ffc3b81d6a514603954889f0edd5e4b44c4ce60b2da99aeb8e"
NAMES = [
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "airplane",
    "bus",
    "train",
    "truck",
    "boat",
    "traffic light",
    "fire hydrant",
    "stop sign",
    "parking meter",
    "bench",
    "bird",
    "cat",
    "dog",
    "horse",
    "sheep",
    "cow",
    "elephant",
    "bear",
    "zebra",
    "giraffe",
    "backpack",
    "umbrella",
    "handbag",
    "tie",
    "suitcase",
    "frisbee",
    "skis",
    "snowboard",
    "sports ball",
    "kite",
    "baseball bat",
    "baseball glove",
    "skateboard",
    "surfboard",
    "tennis racket",
    "bottle",
    "wine glass",
    "cup",
    "fork",
    "knife",
    "spoon",
    "bowl",
    "banana",
    "apple",
    "sandwich",
    "orange",
    "broccoli",
    "carrot",
    "hot dog",
    "pizza",
    "donut",
    "cake",
    "chair",
    "couch",
    "potted plant",
    "bed",
    "dining table",
    "toilet",
    "tv",
    "laptop",
    "mouse",
    "remote",
    "keyboard",
    "cell phone",
    "microwave",
    "oven",
    "toaster",
    "sink",
    "refrigerator",
    "book",
    "clock",
    "vase",
    "scissors",
    "teddy bear",
    "hair drier",
    "toothbrush",
]
CAPTION = "Write one concise sentence describing the main objects and activity in this photo."


def classes(data):
    boxes = []
    for line in data.splitlines():
        label, *coords = line.split()
        require(len(coords) == 4 and 0 <= int(label) < len(NAMES), "invalid COCO label")
        x, y, width, height = map(float, coords)
        require(0 <= x <= 1 and 0 <= y <= 1 and 0 < width <= 1 and 0 < height <= 1, "bad box")
        boxes.append((width * height, int(label)))
    require(boxes, "empty label file")
    return max(boxes)[1], {c for _, c in boxes}


def negatives(labels):
    """Match each positive class to another image with no annotation of that class."""
    # Bipartite matching keeps the class distribution identical on both sides.
    assigned = {}

    def assign(source, seen):
        for target, (_, present) in labels.items():
            if target in seen or labels[source][0] in present:
                continue
            seen.add(target)
            if target not in assigned or assign(assigned[target], seen):
                assigned[target] = source
                return True
        return False

    for key in labels:
        require(assign(key, set()), "cannot balance absent classes")
    return {target: labels[source][0] for target, source in assigned.items()}


def dataset(path):
    require(path.stat().st_size == 6983030, "unexpected COCO128 archive size")
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == ARCHIVE, "unrecognized COCO128 archive")

    from PIL import Image

    with ZipFile(BytesIO(data)) as z:
        images = {}
        labels = {}
        for name in sorted(z.namelist()):
            if re.fullmatch(r"coco128/images/train2017/[0-9]{12}\.jpg", name):
                image = z.read(name)
                with Image.open(BytesIO(image), formats=["JPEG"]) as im:
                    im.load()
                images[int(Path(name).stem)] = image
            elif re.fullmatch(r"coco128/labels/train2017/[0-9]{12}\.txt", name):
                labels[int(Path(name).stem)] = classes(z.read(name))
    require(len(images) == 128 and images.keys() - labels.keys() == {250, 508}, "image set drift")
    require(labels.keys() - images.keys() == {656, 659}, "label set drift")
    paired = {i: labels[i] for i in images if i in labels}
    absent = negatives(paired)
    return images, {i: (c, absent[i]) for i, (c, _) in paired.items()}


def query(image, question):
    part = image_part("data:image/jpeg;base64," + base64.b64encode(image).decode("ascii"))
    binary = question != CAPTION
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": [part, {"type": "text", "text": question}]}],
        # GLM opens reasoning even when enable_thinking is false. Reserve final-answer space.
        "thinking_token_budget": 24 if binary else 96,
        "max_tokens": 48 if binary else 192,
        "seed": 1234,
        "temperature": TEMPERATURE,
    }
    result = request(CHAT, body)
    (choice,) = result["choices"]
    text = choice["message"]["content"]
    reason = choice["finish_reason"]
    require(reason == "stop" or (binary and reason == "length"), "incomplete image reply")
    if binary and text is None:
        text = ""
    row = summarize(body, result["usage"], text, allow_empty=binary)
    require(row["image_tokens"] > 0, "missing image tokens")
    # A truncated yes/no prefix cannot earn credit, even if it looks complete.
    return row | {"finish_reason": reason}, text.strip() if reason == "stop" else ""


def probe(image, pair):
    row, caption = query(image, CAPTION)
    require(len(caption.split()) >= 3, "missing descriptive caption")
    answers = {}
    for class_id in sorted(pair):
        prompt = f"Is this object visible in the photo: {NAMES[class_id]}? Answer only yes or no."
        reply, text = query(image, prompt)
        match = re.fullmatch(r"(yes|no)[.!]?", text, re.IGNORECASE)
        answers[class_id] = reply | {"answer": match[1].lower() if match else "invalid"}
    return {"caption": row, "answers": answers}, caption


def score(rows, pairs):
    require(len(rows) == 128 and len(pairs) == 126 and pairs.keys() <= rows.keys(), "missing data")
    counts = Counter()
    for key, pair in pairs.items():
        for label, expected in zip(pair, ("yes", "no"), strict=True):
            answer = rows[key]["answers"][label]["answer"]
            counts[expected] += answer == expected
            counts["invalid"] += answer == "invalid"
    return {
        "captions": len(rows),
        "matched": len(pairs),
        "positive_correct": counts["yes"],
        "negative_correct": counts["no"],
        "invalid": counts["invalid"],
        "accuracy": (counts["yes"] + counts["no"]) / (2 * len(pairs)),
        "passed": min(counts["yes"], counts["no"]) >= 114 and counts["invalid"] == 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--out", type=Path, help="fresh local directory, omit for offline preflight"
    )
    args = parser.parse_args()
    images, pairs = dataset(args.archive)
    print(f"{len(images)} JPEGs, {len(pairs)} labeled, {2 * len(pairs)} object questions")
    if args.out is None:
        return
    card = contract()
    args.out.mkdir(mode=0o700)
    rows = {}
    with (args.out / "captions.jsonl").open("x") as captions:
        for key, image in images.items():
            pair = pairs.get(key, ())
            row, caption = probe(image, pair)
            rows[key] = row | {"positive_negative": pair}
            print(json.dumps({"image": key, "caption": caption}), file=captions, flush=True)
    require(contract() == card, "server changed during evaluation")
    summary = score(rows, pairs)
    result = dict(card, archive_sha256=ARCHIVE, rows=rows, summary=summary)
    with (args.out / "scores.json").open("x") as out:
        json.dump(result, out, indent=2, allow_nan=False)
    print(json.dumps(summary))
    require(summary["passed"], "COCO128 object-presence gate missed")


if __name__ == "__main__":
    main()
