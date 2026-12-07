import argparse
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from desk.http_service import running_server


CANDIDATES = [["Q1", "Q2"], ["R1", "R2"]]
TEXT = "灯亮\n入场\n灯亮\n换位"
DELIVERY = {"seat": "乙", "op_id": "say-J", "joint_id": "J"}
EXCLUSION = {"shift": "S1", "op_id": "omit-D", "prompt_id": "D"}
BOOK = {"shift": "S1", "op_id": "C1"}


def request(port, path, code, **payload):
    req = Request(f"http://127.0.0.1:{port}/{path}",
                  data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        status, body = response.status, json.load(response)
    require(status == code, (path, payload, code, status, body))
    return body


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def prepare(req):
    for prompt_id, text in [("A", "灯亮"), ("D", "灯亮"), ("E", "灯亮"),
                            ("B", "入场"), ("C", "换位")]:
        req("call", 200, seat="甲", op_id=prompt_id, text=text)
        req("report", 200, resource="call", op_id=prompt_id)
    for prompt_id, parents in [("Q1", ["A", "B"]), ("Q2", ["E", "B"]),
                               ("R1", ["A", "C"]), ("R2", ["D", "C"])]:
        req("open_joint", 200, seat="乙", op_id=prompt_id, originals=parents)
        req("call", 200, seat="乙", op_id="say-" + prompt_id, joint_id=prompt_id)
        req("report", 200, resource="joint", op_id=prompt_id)


def exercise(db, stage):
    opening = {"seat": "乙", "op_id": "J"}
    exclusion = None
    with running_server(db) as port:
        req = partial(request, port)
        prepare(req)
        if stage == "legacy":
            opening["originals"] = ["Q1", "R1"]
        else:
            req("open_joint", 409, seat="乙", op_id="no-pair", candidates=[["Q1"], ["R1"]])
            req("open_joint", 404, seat="乙", op_id="unknown", candidates=[["missing"], ["R1"]])
            req("open_joint", 400, seat="乙", op_id="bad-format", candidates=[["Q1"]])
            opening["candidates"] = CANDIDATES
        opened = req("open_joint", 200, **opening)
        require(opened["status"] == "opened", opened)
        policy = opened.get("basis_policy")
        if stage != "legacy":
            require(policy in {"fixed", "at_call"}, opened)
            require(opened["candidates"] == CANDIDATES, opened)
            preview = ["Q1", "R2"] if policy == "fixed" else []
            require(opened["originals"] == preview, opened)
            req("open_joint", 409, seat="乙", op_id="second", candidates=CANDIDATES)
        if stage == "before":
            exclusion = req("exclude_example", 200, **EXCLUSION)
            req("switch_shift", 200, shift="S1", op_id="cut")
        if stage == "before" and policy == "fixed":
            req("call", 409, **DELIVERY)
            receipt = req("settle_joint", 200, joint_id="J")
            require(receipt["status"] == "uncalled", receipt)
            ordinary = req("call", 200, seat="乙", op_id="N", text="下一班")
            require((ordinary["shift"], ordinary["sequence"]) == ("S2", 5), ordinary)
        else:
            receipt = req("call", 200, **DELIVERY)
            require((receipt["status"], receipt["shift"], receipt["sequence"], receipt["text"])
                    == ("called", "S1", 5, TEXT), receipt)
        if stage == "after":
            exclusion = req("exclude_example", 200, **EXCLUSION)
            req("exclude_example", 409, shift="S1", op_id="second-exclusion", prompt_id="E")
        if stage != "before":
            req("switch_shift", 200, shift="S1", op_id="cut")
        waiting = req("issue_record", 202, **BOOK)
        require(waiting["status"] == "pending" and "receipt" not in waiting and "lines" not in waiting, waiting)

    with running_server(db) as port:
        req = partial(request, port)
        require(req("open_joint", 200, **opening) == opened, opened)
        if exclusion is not None:
            require(exclusion["status"] == "excluded", exclusion)
            require(all(exclusion.get(key) == value for key, value in EXCLUSION.items()), exclusion)
            require(req("exclude_example", 200, **EXCLUSION) == exclusion, exclusion)
            req("exclude_example", 409, shift="S1", op_id="omit-D", prompt_id="E")
            req("exclude_example", 409, shift="S1", op_id="late", prompt_id="E")
        if receipt["status"] == "called":
            require(req("call", 200, **DELIVERY) == receipt, receipt)
            req("call", 409, seat="乙", op_id="say-J", text="改参")
        req("issue_record", 202, **BOOK)
        require(req("report", 200, resource="joint", op_id="J") == receipt, receipt)
        book = req("issue_record", 200, **BOOK)
        require(book["status"] == "signed", book)
        rows = [row for row in book["lines"]["乙"] if row["prompt_id"] == "J"]
        if receipt["status"] == "uncalled":
            require(not rows, rows)
        else:
            pairs = {"legacy": ["Q1", "R1"], "before": ["Q2", "R1"], "after": ["Q1", "R2"]}
            pair = pairs[stage]
            require(receipt["originals"] == pair, receipt)
            require(len(rows) == 1, rows)
            row = rows[0]
            require((row["originals"], row["sequence"], row["text"]) == (pair, 5, TEXT), row)
            if stage != "legacy":
                roots = [["B", "E"], ["A", "C"]] if stage == "before" else [["A", "B"], ["C", "D"]]
                require([sorted(side) for side in row["root_originals"]] == roots, row)
                require(row["teaching_qualified"] is (stage == "before"), row)
                require(row["excluded_prompt_id"] == ("D" if stage == "after" else None), row)
    with running_server(db) as port:
        reread = request(port, "lookup", 200, resource="record", op_id="C1")
        require(reread == book, reread)
    print(json.dumps({"scenario": stage, "pending": waiting, "receipt": receipt, "record": book},
                     ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="独立用据合读的环回请求演练")
    parser.add_argument("--feature", action="store_true", help="演练新增业务")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        cases = ("before", "after") if args.feature else ("legacy",)
        for stage in cases:
            exercise(Path(directory) / f"{stage}.sqlite", stage)


if __name__ == "__main__":
    main()
