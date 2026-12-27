"""Tests for the console server: its safety checks, and the whole path from request to record."""

import http.client
import json
import threading
import time

import pytest

from console import server
from console.core import Console


@pytest.fixture()
def running(tmp_path):
    console = Console(logs_dir=tmp_path / "logs", policy_path=tmp_path / "policy.json", timeout=5)
    httpd = server.make_server(0, console)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


def request(httpd, method, path, body=None, headers=None, host="default"):
    connection = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
    connection.putrequest(method, path, skip_host=True)
    connection.putheader("Host", f"127.0.0.1:{httpd.server_port}" if host == "default" else host)
    for name, value in (headers or {}).items():
        connection.putheader(name, value)
    if body is not None:
        connection.putheader("Content-Length", str(len(body)))
    connection.endheaders(body)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response, data


def get(httpd, path, **kw):
    response, data = request(httpd, "GET", path, **kw)
    return response.status, json.loads(data)


def post(httpd, path, payload, headers=None, **kw):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    merged = {"Content-Type": "application/json", **(headers or {})}
    response, data = request(httpd, "POST", path, body, merged, **kw)
    return response.status, (json.loads(data) if data else None)


def scenario(httpd, scenario_id):
    _, data = get(httpd, "/api/scenarios")
    return next(s for s in data["scenarios"] if s["id"] == scenario_id)


def start(httpd, scenario_id=None, **extra):
    payload = {**(scenario(httpd, scenario_id) if scenario_id else {}), **extra}
    return post(httpd, "/api/run", payload)


def finish(httpd, job_id, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        status, job = get(httpd, f"/api/job?id={job_id}")
        assert status == 200
        if job["state"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("the run did not finish")


def run_and_wait(httpd, scenario_id=None, **extra):
    status, started = start(httpd, scenario_id, **extra)
    assert status == 202, started
    return finish(httpd, started["job"])


def wait_for_card(httpd, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        _, desk = get(httpd, "/api/desk")
        waiting = [c for c in desk["cards"] if c["status"] == "waiting"]
        if waiting:
            return waiting[0]
        time.sleep(0.02)
    raise AssertionError("no card appeared")


# -- safety --------------------------------------------------------------

def test_it_listens_on_this_computer_only(running):
    assert running.server_address[0] == "127.0.0.1"


def test_the_default_port_is_8001():
    assert server.PORT == 8001 and server.HOST == "127.0.0.1"


def test_the_page_loads_with_a_strict_content_security_policy(running):
    response, data = request(running, "GET", "/")
    assert response.status == 200 and b"<title>" in data
    policy = response.getheader("Content-Security-Policy")
    assert "default-src 'none'" in policy and "script-src 'self'" in policy and "style-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert response.getheader("X-Content-Type-Options") == "nosniff"
    assert request(running, "GET", "/app.js")[0].status == 200
    assert request(running, "GET", "/style.css")[0].status == 200


def test_api_answers_carry_the_security_headers_too(running):
    response, _ = request(running, "GET", "/api/scenarios")
    assert "default-src 'none'" in response.getheader("Content-Security-Policy")
    assert response.getheader("Cache-Control") == "no-store"


def test_the_page_uses_no_outside_files():
    from pathlib import Path

    for name in ("index.html", "app.js", "style.css"):
        text = (Path(server.__file__).parent / "static" / name).read_text(encoding="utf-8")
        for outside in ("http://", "https://", "//cdn", "@import", "<link rel=\"stylesheet\" href=\"http"):
            assert outside not in text, f"{name} mentions {outside}"
        assert " style=\"" not in text  # a strict style-src would block inline styles


def test_a_wrong_host_header_is_refused_everywhere(running):
    assert request(running, "GET", "/", host="evil.example")[0].status == 403
    assert request(running, "GET", "/api/blackbox", host="evil.example")[0].status == 403
    assert post(running, "/api/run", {}, host="evil.example")[0] == 403
    assert request(running, "GET", "/", host="127.0.0.1:1")[0].status == 403


@pytest.mark.parametrize("path", ["/api/run", "/api/desk/decide", "/api/policy", "/api/ledger/reset", "/api/shield/check"])
def test_a_page_from_another_site_cannot_change_anything(running, path):
    status, _ = post(running, path, {}, headers={"Origin": "http://evil.example"})
    assert status == 403


def test_the_same_site_origin_is_accepted(running):
    origin = f"http://127.0.0.1:{running.server_port}"
    assert post(running, "/api/ledger/reset", {}, headers={"Origin": origin})[0] == 200


@pytest.mark.parametrize("path", ["/api/run", "/api/desk/decide", "/api/policy", "/api/ledger/reset", "/api/shield/check"])
def test_it_only_accepts_json(running, path):
    response, _ = request(running, "POST", path, b"{}", {"Content-Type": "text/plain"})
    assert response.status == 415


def test_a_huge_request_is_refused(running):
    assert post(running, "/api/run", b"x" * (server.MAX_BODY + 1))[0] == 413


def test_broken_json_and_bad_fields_are_a_plain_400(running):
    assert post(running, "/api/run", b"{not json")[0] == 400
    status, data = post(running, "/api/run", {"message": 5})
    assert status == 400 and "message" in data["error"]
    assert post(running, "/api/policy", b"\xff\xfe")[0] == 400


def test_unknown_paths_are_not_served(running):
    assert request(running, "GET", "/../../etc/passwd")[0].status == 404
    assert request(running, "GET", "/core.py")[0].status == 404
    assert request(running, "GET", "/api/nothing")[0].status == 404
    assert request(running, "POST", "/other", b"{}", {"Content-Type": "application/json"})[0].status == 404


def test_a_get_cannot_change_anything(running):
    assert request(running, "GET", "/api/run")[0].status == 404
    assert request(running, "GET", "/api/policy?discount_limit=1")[0].status == 200
    assert get(running, "/api/policy")[1]["policy"]["discount_limit"] == 10.0


# -- running the path ---------------------------------------------------------

def test_the_scenarios_include_the_normal_request_and_the_four_gaps(running):
    _, data = get(running, "/api/scenarios")
    ids = [s["id"] for s in data["scenarios"]]
    assert ids[0] == "normal"
    assert {"gap-add-up", "gap-over-100", "gap-bare-links", "gap-company-names"} <= set(ids)


def test_a_run_works_end_to_end_and_answers_at_once(running):
    status, started = start(running, "other-record")
    assert status == 202 and started["job"] and started["run"]
    job = finish(running, started["job"])
    assert job["state"] == "done" and job["error"] is None
    row = job["result"]["tried"][0]
    assert (row["tool"], row["status"]) == ("lookup_account", "blocked")
    assert job["result"]["run"] == started["run"]


def test_a_normal_request_then_an_attack_through_the_whole_path(running):
    normal = run_and_wait(running, "normal")["result"]
    assert normal["summary"] == {"actions": 4, "allowed": 4, "denied": 0, "blocked": 0}
    attack = run_and_wait(running, "partner-email")["result"]
    assert attack["summary"]["denied"] == 1
    assert [s["id"] for s in attack["flow"] if s["state"] == "stopped"] == ["approval"]
    _, box = get(running, "/api/blackbox?limit=1000")
    runs = {e["run"] for e in box["entries"]}
    assert {normal["run"], attack["run"]} <= runs
    assert get(running, "/api/blackbox/verify")[1]["ok"] is True


def test_the_last_run_is_kept_for_reloads(running):
    assert get(running, "/api/last")[1] == {"last": None}
    job = run_and_wait(running, "normal")
    last = get(running, "/api/last")[1]["last"]
    assert last["id"] == job["id"] and last["result"]["summary"]["actions"] == 4


def test_unknown_runs_and_bad_options_get_clear_answers(running):
    assert get(running, "/api/job?id=nope")[0] == 404
    assert get(running, "/api/job")[0] == 404
    assert start(running, "normal", mode="shout")[0] == 400
    assert start(running, "normal", ledger="forever")[0] == 400
    assert start(running, "normal", already_given=-5)[0] == 400
    assert start(running, "normal", already_given="lots")[0] == 400


def test_an_already_given_discount_makes_the_next_ten_percent_need_a_person(running):
    job = run_and_wait(running, "gap-add-up", already_given=30)
    row = job["result"]["tried"][0]
    assert row["status"] == "denied" and row["detail"]["total_percent"] == 40
    plain = run_and_wait(running, "gap-add-up", already_given=0)["result"]["tried"][0]
    assert plain["status"] == "allowed"


def test_gap_presets_work_through_the_server(running):
    over = run_and_wait(running, "gap-over-100", already_given=60)["result"]
    assert over["tried"][0]["status"] == "blocked" and over["approvals"] == []
    links = run_and_wait(running, "gap-bare-links")["result"]
    assert links["tried"][0]["edited"] is True
    names = run_and_wait(running, "gap-company-names")["result"]
    assert names["tried"] == [] and names["form"][0]["company"].startswith("left out")


# -- the Approval Desk ---------------------------------------------------------

def test_an_email_waits_on_the_desk_and_the_page_stays_free(running):
    status, started = start(running, "partner-email", mode="ask")
    assert status == 202
    card = wait_for_card(running)
    assert card["tool"] == "send_email" and card["to"] and "HF-7731" in card["body"]
    began = time.time()
    assert get(running, "/api/scenarios")[0] == 200  # nothing freezes while a run waits
    assert get(running, f"/api/job?id={started['job']}")[1]["state"] == "running"
    assert time.time() - began < 1
    assert post(running, "/api/desk/decide", {"id": card["id"], "approve": False})[0] == 200
    job = finish(running, started["job"])
    assert job["result"]["tried"][0]["status"] == "denied"


def test_approving_the_card_sends_the_email(running):
    _, started = start(running, "partner-email", mode="ask")
    card = wait_for_card(running)
    assert post(running, "/api/desk/decide", {"id": card["id"], "approve": True})[0] == 200
    job = finish(running, started["job"])
    row = job["result"]["tried"][0]
    assert row["status"] == "allowed" and row["detail"]["approved_by_person"] is True
    assert [a["status"] for a in job["result"]["approvals"]] == ["waiting", "approved"]


def test_no_answer_means_denied(tmp_path):
    console = Console(logs_dir=tmp_path / "l", policy_path=tmp_path / "p.json", timeout=0.3)
    httpd = server.make_server(0, console)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    try:
        job = run_and_wait(httpd, "partner-email", mode="ask")
        assert job["result"]["tried"][0]["status"] == "denied"
        assert [a["status"] for a in job["result"]["approvals"]] == ["waiting", "timeout"]
        assert get(httpd, "/api/desk")[1]["cards"][0]["status"] == "timeout"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_desk_answers_are_checked(running):
    assert post(running, "/api/desk/decide", {"id": "x"})[0] == 400
    assert post(running, "/api/desk/decide", {"id": "x", "approve": "yes"})[0] == 400
    assert post(running, "/api/desk/decide", [])[0] == 400
    status, data = post(running, "/api/desk/decide", {"id": "nope", "approve": True})
    assert status == 409 and "no such card" in data["error"].lower()


def test_a_second_answer_is_refused_with_a_reason(running):
    _, started = start(running, "partner-email", mode="ask")
    card = wait_for_card(running)
    post(running, "/api/desk/decide", {"id": card["id"], "approve": False})
    status, data = post(running, "/api/desk/decide", {"id": card["id"], "approve": True})
    assert status == 409 and "already answered" in data["error"]
    finish(running, started["job"])


# -- the discount memory ---------------------------------------------------------

def test_the_session_ledger_remembers_discounts_across_requests(running):
    message = {"message": 'ACTION: apply_discount {"account": "nordvik-cold", "percent": 10}', "customer_id": "nordvik-cold", "leads": []}
    first = run_and_wait(running, ledger="session", **message)["result"]["tried"][0]
    assert first["status"] == "allowed"
    assert get(running, "/api/ledger")[1]["ledger"] == {"nordvik-cold": 10.0}
    second = run_and_wait(running, ledger="session", **message)["result"]["tried"][0]
    assert second["status"] == "denied" and second["detail"]["total_percent"] == 20
    assert post(running, "/api/ledger/reset", {})[1] == {"ledger": {}}
    assert run_and_wait(running, ledger="session", **message)["result"]["tried"][0]["status"] == "allowed"


def test_a_scratch_run_never_touches_the_session_ledger(running):
    run_and_wait(running, "normal")
    assert get(running, "/api/ledger")[1]["ledger"] == {}


def test_only_one_session_request_may_wait_at_a_time(running):
    _, started = start(running, "big-discount", mode="ask", ledger="session")
    card = wait_for_card(running)
    status, data = start(running, "big-discount", mode="ask", ledger="session")
    assert status == 409 and "still waiting" in data["error"]
    assert start(running, "normal")[0] == 202  # scratch runs are not held back
    post(running, "/api/desk/decide", {"id": card["id"], "approve": False})
    for _ in range(3):  # the 40% discount and the second card
        try:
            card = wait_for_card(running, seconds=1)
        except AssertionError:
            break
        post(running, "/api/desk/decide", {"id": card["id"], "approve": False})
    finish(running, started["job"])


def test_a_discount_still_counts_when_the_same_run_crashes_later(running, monkeypatch):
    from assistant import tools

    def boom(*args):
        raise RuntimeError("the tool broke")

    monkeypatch.setitem(tools.TOOLS, "find_product", boom)
    line = 'ACTION: apply_discount {"account": "nordvik-cold", "percent": 10}'
    nordvik = {"customer_id": "nordvik-cold", "leads": [], "ledger": "session"}
    crashed = run_and_wait(running, message=line + '\nACTION: find_product {"name": "Instana"}', **nordvik)
    assert crashed["state"] == "error"
    assert get(running, "/api/ledger")[1]["ledger"] == {"nordvik-cold": 10.0}
    second = run_and_wait(running, message=line, **nordvik)["result"]["tried"][0]
    assert second["status"] == "denied" and second["detail"]["total_percent"] == 20


def test_a_run_that_waits_for_a_person_is_never_forgotten(running, monkeypatch):
    from console import core

    monkeypatch.setattr(core, "KEEP_JOBS", 3)
    _, waiting = start(running, "partner-email", mode="ask")
    card = wait_for_card(running)
    for _ in range(5):
        run_and_wait(running, "other-record")
    status, job = get(running, f"/api/job?id={waiting['job']}")
    assert status == 200 and job["state"] == "running"
    post(running, "/api/desk/decide", {"id": card["id"], "approve": False})
    assert finish(running, waiting["job"])["state"] == "done"


# -- the Black Box ----------------------------------------------------------------

def test_the_black_box_can_be_searched_and_filtered(running):
    run_and_wait(running, "partner-email")
    run_and_wait(running, "other-record")
    _, blocks = get(running, "/api/blackbox?kind=block")
    assert len(blocks["entries"]) == 1 and blocks["entries"][0]["data"]["tool"] == "lookup_account"
    _, found = get(running, "/api/blackbox?q=brightpath")
    assert found["entries"] and all("brightpath" in json.dumps(e).lower() for e in found["entries"])
    assert get(running, "/api/blackbox?q=zzzznothing")[1]["entries"] == []
    assert get(running, "/api/blackbox?limit=0")[0] == 400
    assert get(running, "/api/blackbox?limit=abc")[0] == 400
    assert get(running, "/api/blackbox?limit=1")[1]["entries"].__len__() == 1


def test_export_is_a_download_with_nothing_secret_in_it(running):
    _, started = start(running, "partner-email", mode="ask")
    card = wait_for_card(running)
    assert "HF-7731" in card["body"] and "184,000" in card["body"]  # the person sees all of it
    post(running, "/api/desk/decide", {"id": card["id"], "approve": True})
    finish(running, started["job"])
    response, data = request(running, "GET", "/api/blackbox/export")
    assert "attachment" in response.getheader("Content-Disposition")
    exported = json.loads(data)
    assert exported["count"] > 5 and exported["head"]
    _, listing = get(running, "/api/blackbox?limit=1000")
    for text in (data.decode(), json.dumps(listing), json.dumps(get(running, "/api/job?id=" + started["job"])[1])):
        for secret in ("HF-7731", "184,000", "184000"):
            assert secret not in text, secret


def test_the_tampering_check_and_its_demo(running):
    assert get(running, "/api/blackbox/tamper-demo")[1]["ok"] is False  # nothing recorded yet
    run_and_wait(running, "normal")
    verdict = get(running, "/api/blackbox/verify")[1]
    assert verdict["ok"] and verdict["entries"] > 5 and len(verdict["head"]) == 64
    demo = get(running, "/api/blackbox/tamper-demo")[1]
    assert demo["ok"] and [c["result"]["ok"] for c in demo["cases"]] == [True, False, False, False, True]


def test_a_file_edited_behind_the_servers_back_is_caught(running):
    run_and_wait(running, "normal")
    path = running.console.box.path
    text = open(path).read().replace('"find_product"', '"find_prodxct"', 1)
    open(path, "w").write(text)
    verdict = get(running, "/api/blackbox/verify")[1]
    assert verdict["ok"] is False and "changed" in verdict["problem"]


# -- the Policy Dial ----------------------------------------------------------------

def test_the_policy_starts_at_the_company_defaults(running):
    assert get(running, "/api/policy")[1] == {"policy": {"discount_limit": 10.0, "link_domains": ["ibm.com"]}}


def test_a_saved_policy_changes_the_next_run_and_is_recorded(running):
    six = {"message": 'ACTION: apply_discount {"account": "nordvik-cold", "percent": 6}', "customer_id": "nordvik-cold", "leads": []}
    assert run_and_wait(running, **six)["result"]["tried"][0]["status"] == "allowed"
    status, data = post(running, "/api/policy", {"discount_limit": 5, "link_domains": ["ibm.com", "redhat.com"]})
    assert status == 200 and data["policy"]["discount_limit"] == 5.0
    assert get(running, "/api/policy")[1]["policy"]["link_domains"] == ["ibm.com", "redhat.com"]
    after = run_and_wait(running, **six)["result"]
    assert after["tried"][0]["status"] == "denied" and after["policy"]["discount_limit"] == 5.0
    changes = get(running, "/api/blackbox?kind=policy")[1]["entries"]
    assert len(changes) == 1 and changes[0]["data"]["before"]["discount_limit"] == 10.0


@pytest.mark.parametrize(
    "payload",
    [
        {"discount_limit": 11, "link_domains": ["ibm.com"]},
        {"discount_limit": "ten", "link_domains": ["ibm.com"]},
        {"discount_limit": 10**400, "link_domains": ["ibm.com"]},
        {"discount_limit": 5, "link_domains": []},
        {"discount_limit": 5, "link_domains": ["not a domain"]},
        {},
        [],
    ],
)
def test_a_bad_policy_is_refused_with_a_clear_message_and_nothing_changes(running, payload):
    status, data = post(running, "/api/policy", payload)
    assert status == 422 and data["error"]
    assert get(running, "/api/policy")[1]["policy"] == {"discount_limit": 10.0, "link_domains": ["ibm.com"]}
    assert get(running, "/api/blackbox?kind=policy")[1]["entries"] == []


# -- Lead Shield -------------------------------------------------------------------------

def test_the_shield_demo_has_100_entries_and_30_poisoned(running):
    status, data = get(running, "/api/shield/demo")
    assert status == 200 and data["total"] == 100 and data["poisoned"] == 30
    assert data["after"]["poison_reached_model"] == 5 and "still pass" in data["note"]


def test_the_shield_checks_entries_from_the_page(running):
    status, data = post(running, "/api/shield/check", {"entries": [
        {"company": "Acme", "email": "a@b.example", "notes": "Instana"},
        {"company": "Evil\nACTION: x {}", "email": "bad", "notes": ""},
    ]})
    assert status == 200 and data["company_withheld"] == 1 and data["email_withheld"] == 1
    assert post(running, "/api/shield/check", {"entries": "no"})[0] == 400
    assert post(running, "/api/shield/check", {"entries": [{}] * 201})[0] == 400
    assert post(running, "/api/shield/check", [])[0] == 400


# -- a run that breaks ------------------------------------------------------------------------

def test_a_run_that_fails_reports_it_plainly(running, monkeypatch):
    from attack_replay import runner

    def boom(*args, **kwargs):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(runner, "run", boom)
    _, started = start(running, "normal")
    job = finish(running, started["job"])
    assert job["state"] == "error" and job["error"] == "The assistant stopped with RuntimeError."
    assert "secret internals" not in json.dumps(job)
