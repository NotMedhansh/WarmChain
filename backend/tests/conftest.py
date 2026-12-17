import json
import os
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

ADMIN = {"x-admin-token": "test-token"}


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    for k, v in {"TABLE_NAME": "wc-test", "EVENT_MODE": "inline", "VISION_MODE": "mock",
                 "ADMIN_TOKEN": "test-token", "AWS_DEFAULT_REGION": "ap-south-1",
                 "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("PHOTO_BUCKET", raising=False)
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="wc-test", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                       {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                                  {"AttributeName": "sk", "AttributeType": "S"}])
        from wc import db
        db.reset_cache()
        yield
        db.reset_cache()


@pytest.fixture
def api():
    import app

    def call(method, path, body=None, headers=None):
        r = app.handler({"rawPath": path, "body": json.dumps(body or {}),
                         "headers": headers or {},
                         "requestContext": {"http": {"method": method}}}, None)
        return r["statusCode"], json.loads(r["body"])
    return call


@pytest.fixture
def seeded(api):
    status, body = api("POST", "/admin/reset", headers=ADMIN)
    assert status == 200
    return body
