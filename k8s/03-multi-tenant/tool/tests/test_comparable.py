import pytest

from natsync.comparable import Limits, Permissions, Tenant, User


def test_permissions_from_yaml_empty():
    assert Permissions.from_yaml(None) == Permissions()
    assert Permissions.from_yaml({}) == Permissions()
    assert Permissions().is_empty


def test_permissions_from_yaml_full():
    p = Permissions.from_yaml({
        "publish": {"allow": ["orders.>"], "deny": ["orders.secret"]},
        "subscribe": {"allow": ["_INBOX.>"], "deny": []},
    })
    assert p.allow_pub == ("orders.>",)
    assert p.deny_pub == ("orders.secret",)
    assert p.allow_sub == ("_INBOX.>",)
    assert p.deny_sub == ()
    assert not p.is_empty


def test_limits_defaults():
    assert Limits.from_yaml(None) == Limits()
    assert Limits.from_yaml({}) == Limits()


def test_limits_overrides():
    L = Limits.from_yaml({"connections": 200, "subscriptions": 2000, "payloadBytes": 2048, "dataBytes": 4096})
    assert L == Limits(connections=200, subscriptions=2000, payload_bytes=2048, data_bytes=4096)


def test_tenant_from_yaml_minimal():
    t = Tenant.from_yaml({"metadata": {"name": "team-alpha"}})
    assert t.name == "team-alpha"
    assert t.namespace == "nats-platform"
    assert t.limits == Limits()
    assert [u.name for u in t.users] == ["app"]


def test_tenant_from_yaml_with_users_and_perms():
    t = Tenant.from_yaml({
        "metadata": {"name": "team-alpha", "namespace": "team-alpha-prod"},
        "spec": {
            "limits": {"connections": 50},
            "users": [
                {"name": "app"},
                {
                    "name": "orders-svc",
                    "permissions": {
                        "publish": {"allow": ["orders.>"]},
                        "subscribe": {"allow": ["_INBOX.>"]},
                    },
                },
            ],
        },
    })
    assert t.namespace == "team-alpha-prod"
    assert t.limits.connections == 50
    assert len(t.users) == 2
    assert t.users[0] == User(tenant="team-alpha", name="app")
    assert t.users[1].name == "orders-svc"
    assert t.users[1].permissions.allow_pub == ("orders.>",)


def test_tenant_from_yaml_requires_name():
    with pytest.raises(ValueError, match="metadata.name is required"):
        Tenant.from_yaml({"metadata": {}})


def test_tenant_equality_ignores_users():
    base = {"metadata": {"name": "t"}}
    a = Tenant.from_yaml(base)
    b = Tenant.from_yaml({**base, "spec": {"users": [{"name": "x"}]}})
    assert a == b  # users excluded from comparison


def test_tenant_get_changed_fields_namespace():
    a = Tenant.from_yaml({"metadata": {"name": "t", "namespace": "old"}})
    b = Tenant.from_yaml({"metadata": {"name": "t", "namespace": "new"}})
    assert a.get_changed_fields(b) == ["namespace"]


def test_tenant_get_changed_fields_limits():
    a = Tenant.from_yaml({"metadata": {"name": "t"}})
    b = Tenant.from_yaml({"metadata": {"name": "t"}, "spec": {"limits": {"connections": 999}}})
    assert a.get_changed_fields(b) == ["limits"]
