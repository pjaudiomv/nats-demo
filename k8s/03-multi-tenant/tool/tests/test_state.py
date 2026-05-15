import textwrap

import pytest
from pyfakefs.fake_filesystem import FakeFilesystem

from natsync.state import ExpectedState, ExpectedStateLoadError


def test_load_single_tenant(fs: FakeFilesystem):
    fs.create_file("configs/team-alpha.yaml", contents=textwrap.dedent("""
        apiVersion: nats-platform/v1
        kind: Tenant
        metadata:
          name: team-alpha
          namespace: team-alpha-prod
        spec:
          limits:
            connections: 200
            subscriptions: 2000
            payloadBytes: 1048576
            dataBytes: 104857600
          users:
            - name: app
            - name: orders-svc
              permissions:
                publish:
                  allow: ["orders.>"]
    """))
    expected = ExpectedState("configs")
    assert len(expected.tenants) == 1
    t = expected.tenants[0]
    assert t.name == "team-alpha"
    assert t.namespace == "team-alpha-prod"
    assert t.limits.connections == 200
    assert [u.name for u in t.users] == ["app", "orders-svc"]
    assert t.users[1].permissions.allow_pub == ("orders.>",)


def test_load_multi_doc(fs: FakeFilesystem):
    fs.create_file("configs/all.yaml", contents=textwrap.dedent("""
        ---
        apiVersion: nats-platform/v1
        kind: Tenant
        metadata: { name: team-alpha }
        ---
        apiVersion: nats-platform/v1
        kind: Tenant
        metadata: { name: team-beta }
    """))
    expected = ExpectedState("configs")
    assert {t.name for t in expected.tenants} == {"team-alpha", "team-beta"}


def test_load_recurses_into_subdirs(fs: FakeFilesystem):
    body = "apiVersion: nats-platform/v1\nkind: Tenant\nmetadata: { name: %s }\n"
    fs.create_file("configs/team-a/tenant.yaml", contents=body % "team-a")
    fs.create_file("configs/nested/team-b.yml", contents=body % "team-b")
    expected = ExpectedState("configs")
    assert {t.name for t in expected.tenants} == {"team-a", "team-b"}


def test_load_skips_non_tenant_docs(fs: FakeFilesystem):
    fs.create_file("configs/mixed.yaml", contents=textwrap.dedent("""
        ---
        apiVersion: v1
        kind: ConfigMap
        metadata: { name: unrelated }
        ---
        apiVersion: nats-platform/v1
        kind: Tenant
        metadata: { name: team-alpha }
    """))
    expected = ExpectedState("configs")
    assert [t.name for t in expected.tenants] == ["team-alpha"]


def test_load_rejects_missing_name(fs: FakeFilesystem):
    fs.create_file("configs/bad.yaml", contents=textwrap.dedent("""
        apiVersion: nats-platform/v1
        kind: Tenant
        spec: {}
    """))
    with pytest.raises(ExpectedStateLoadError):
        ExpectedState("configs")


def test_load_rejects_duplicate_tenant(fs: FakeFilesystem):
    body = "apiVersion: nats-platform/v1\nkind: Tenant\nmetadata: { name: dup }\n"
    fs.create_file("configs/a.yaml", contents=body)
    fs.create_file("configs/b.yaml", contents=body)
    with pytest.raises(ExpectedStateLoadError, match="duplicate"):
        ExpectedState("configs")


def test_load_rejects_invalid_yaml(fs: FakeFilesystem):
    fs.create_file("configs/broken.yaml", contents="key: : :\n")
    with pytest.raises(ExpectedStateLoadError):
        ExpectedState("configs")


def test_users_flat_list_across_tenants(fs: FakeFilesystem):
    fs.create_file("configs/a.yaml", contents=textwrap.dedent("""
        apiVersion: nats-platform/v1
        kind: Tenant
        metadata: { name: team-alpha }
        spec:
          users:
            - name: app
            - name: orders-svc
    """))
    fs.create_file("configs/b.yaml", contents=textwrap.dedent("""
        apiVersion: nats-platform/v1
        kind: Tenant
        metadata: { name: team-beta }
        # default user list -> [{name: app}]
    """))
    expected = ExpectedState("configs")
    keys = {(u.tenant, u.name) for u in expected.users}
    assert keys == {("team-alpha", "app"), ("team-alpha", "orders-svc"), ("team-beta", "app")}
