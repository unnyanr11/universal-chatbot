import pytest
from test_booking import booking_seed
from test_foundation import auth

ROOT = "/v1/projects/cedar"


def route_definition():
    return {
        "name": "Route a request",
        "nodes": [
            {"type": "collect", "key": "priority", "value_type": "boolean"},
            {"type": "branch", "key": "priority", "equals": True, "target": 2, "else_target": 4},
            {"type": "set_variable", "key": "response", "arguments": {"value": "High priority"}},
            {
                "type": "message",
                "key": "reply",
                "arguments": {"value": "$response"},
                "next_target": 5,
            },
            {"type": "message", "key": "reply", "arguments": {"value": "Standard request"}},
            {"type": "end"},
        ],
    }


@pytest.mark.parametrize(
    "priority,expected,visited",
    [
        (True, "High priority", [0, 1, 2, 3, 5]),
        (False, "Standard request", [0, 1, 4, 5]),
    ],
)
def test_alternative_paths_and_typed_values(setup, priority, expected, visited):
    client, _ = setup
    h = auth(client)
    created = client.post(ROOT + "/workflows", headers=h, json=route_definition())
    assert created.status_code == 201, created.text
    url = ROOT + "/workflows/" + created.json()["id"]
    run = client.post(
        url + "/runs", headers=h, json={"version": 1, "idempotency_key": "graph-run-1"}
    ).json()
    assert run["state"] == "waiting"
    finished = client.post(
        ROOT + f"/workflow-runs/{run['id']}/resume",
        headers=h,
        json={"revision": run["revision"], "value": priority},
    )
    assert finished.status_code == 200, finished.text
    result = finished.json()
    assert result["state"] == "succeeded" and result["next"] is None
    assert result["variables"]["reply"] == expected
    assert [step["node"] for step in result["trace"]] == visited
    assert result["trace"][1]["matched"] is priority
    assert result["trace"][-2]["message"] == expected
    summary = client.get(ROOT + "/workflow-runs?summary=true", headers=h).json()["items"]
    assert summary == [
        {
            "id": result["id"],
            "state": "succeeded",
            "dry_run": True,
            "cursor": result["cursor"],
            "revision": result["revision"],
        }
    ]
    detail = client.get(ROOT + "/workflow-runs/" + result["id"], headers=h)
    assert detail.json() == result
    workflows = client.get(ROOT + "/workflows", headers=h).json()["items"]
    assert workflows[0]["versions"][0]["definition"]["nodes"][1]["else_target"] == 4


def test_graph_rejects_unreachable_steps_and_variable_not_defined_on_all_paths(setup):
    client, _ = setup
    h = auth(client)
    body = route_definition()
    body["nodes"][1]["else_target"] = 5
    assert client.post(ROOT + "/workflows", headers=h, json=body).status_code == 422
    body = route_definition()
    body["nodes"][4]["arguments"]["value"] = "$response"
    assert client.post(ROOT + "/workflows", headers=h, json=body).status_code == 422
    body = route_definition()
    body["nodes"][3]["next_target"] = 0
    assert client.post(ROOT + "/workflows", headers=h, json=body).status_code == 422
    body = route_definition()
    body["nodes"][4] = {"type": "confirmation", "key": "booking"}
    assert client.post(ROOT + "/workflows", headers=h, json=body).status_code == 422


def test_workflow_builder_requires_writer(setup):
    client, app = setup
    booking_seed(app)
    h = auth(client)
    regular = auth(client, "second")
    created = client.post(ROOT + "/workflows", headers=h, json=route_definition())
    assert created.status_code == 201
    assert client.get(ROOT + "/workflows", headers=regular).status_code == 403
    url = ROOT + "/workflows/" + created.json()["id"]
    assert (
        client.post(
            url + "/runs", headers=regular, json={"version": 1, "idempotency_key": "not-writer"}
        ).status_code
        == 403
    )
