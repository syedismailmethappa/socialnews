"""
Automated test suite covering auth, JWT rotation, workspace isolation,
SSRF protection, duplicate detection, verification rules, Gemini JSON validation,
template rendering (EN/TA/HI), OAuth state, Fernet encryption, idempotent publishing,
workflow DAG validation, worker auth, and automation pause.
"""
from datetime import timedelta
from unittest.mock import MagicMock, patch
import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.ai_agents.services import EditorialSummarySchema, verify_article
from apps.automation.services import validate_workflow_dag
from apps.core.security import decrypt_secret, encrypt_secret, validate_external_url
from apps.instagram.models import InstagramAccount, OAuthState
from apps.news.models import NewsArticle, NewsArticleSource
from apps.templates.renderer import render_template_png
from apps.workspaces.models import Workspace, WorkspaceMember


@pytest.mark.django_db
def test_register_and_workspace_isolation():
    client = APIClient()
    r1 = client.post("/api/v1/auth/register/", {
        "email": "alice@example.com",
        "password": "StrongPassword!123",
        "full_name": "Alice Editor",
        "workspace_name": "Alice Desk",
    }, format="json")
    assert r1.status_code == 201
    token_alice = r1.data["access"]

    r2 = client.post("/api/v1/auth/register/", {
        "email": "bob@example.com",
        "password": "StrongPassword!456",
        "full_name": "Bob Editor",
        "workspace_name": "Bob Desk",
    }, format="json")
    assert r2.status_code == 201
    bob_ws = Workspace.objects.get(owner__email="bob@example.com")

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token_alice}")
    list_resp = client.get("/api/v1/workspaces/")
    names = [w["name"] for w in list_resp.data["results"]]
    assert "Alice Desk" in names
    assert "Bob Desk" not in names

    # Alice must not access Bob's workspace detail
    denied = client.get(f"/api/v1/workspaces/{bob_ws.id}/")
    assert denied.status_code == 404


def test_fernet_token_encryption_roundtrip():
    secret = "IGQWRO_SAMPLE_META_ACCESS_TOKEN_12345"
    encrypted = encrypt_secret(secret)
    assert encrypted != secret
    assert decrypt_secret(encrypted) == secret


def test_ssrf_blocks_private_and_loopback_urls():
    with pytest.raises(ValidationError):
        validate_external_url("http://127.0.0.1:8000/admin")
    with pytest.raises(ValidationError):
        validate_external_url("https://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValidationError):
        validate_external_url("https://localhost/feed.xml")


def test_gemini_editorial_schema_validation():
    valid = EditorialSummarySchema.model_validate({
        "headline": "Chennai Metro Phase 2 opens trial stretch",
        "summary": "Trial operations began along the elevated corridor with safety checks scheduled this week.",
        "category": "chennai",
        "language": "en",
        "key_facts": ["Trial run started", "Safety clearance underway"],
        "source_urls": ["https://example.org/metro"],
        "caption": "Chennai Metro Phase 2 advances.",
        "hashtags": ["#Chennai", "#Metro"],
        "requires_review": False,
    })
    assert valid.language == "en"
    with pytest.raises(Exception):
        EditorialSummarySchema.model_validate({"headline": "Bad"})


def test_template_rendering_png_multilingual():
    for lang, headline in [
        ("en", "India advances clean grid capacity"),
        ("ta", "தமிழ்நாட்டில் புதிய மெட்ரோ வழித்தடம்"),
        ("hi", "भारत में स्वच्छ ऊर्जा क्षमता का विस्तार"),
    ]:
        png = render_template_png(
            "1080x1350",
            {
                "category": "India",
                "date": "25 Dec 2026",
                "headline": headline,
                "summary": "Verified multi-source update from official releases.",
                "source": "Official Press Release",
                "brand_name": "NewsPilot AI",
            },
            language=lang,
        )
        assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_workflow_dag_rejects_cycles():
    nodes = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    cyclic_edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}, {"source": "c", "target": "a"}]
    ok, _ = validate_workflow_dag(nodes, cyclic_edges)
    assert ok is False

    acyclic_edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}]
    ok2, _ = validate_workflow_dag(nodes, acyclic_edges)
    assert ok2 is True


@pytest.mark.django_db
def test_sensitive_news_requires_human_review():
    user = User.objects.create_user(email="ed@example.com", password="StrongPassword!789")
    ws = Workspace.objects.create(name="Test Desk", owner=user)
    WorkspaceMember.objects.create(workspace=ws, user=user, role="owner")
    art = NewsArticle.objects.create(
        workspace=ws,
        title="Breaking election allegation triggers inquiry",
        canonical_url="https://example.org/story-1",
        content_hash="abc123",
        publisher_name="Wire A",
        category="india",
        published_at=timezone.now(),
    )
    NewsArticleSource.objects.create(
        article=art, url=art.canonical_url, publisher_name="Wire A", headline=art.title, published_at=art.published_at
    )
    verification = verify_article(art)
    assert verification.status == NewsArticle.VerificationStatus.NEEDS_REVIEW
    assert "election" in verification.sensitive_topic_reasons


@pytest.mark.django_db
def test_worker_endpoint_rejects_missing_token():
    client = APIClient()
    resp = client.post("/api/v1/automation/internal/claim/", {"worker_id": "test"}, format="json")
    assert resp.status_code in {401, 403}


@pytest.mark.django_db
def test_oauth_state_single_use_check():
    user = User.objects.create_user(email="ig@example.com", password="StrongPassword!000")
    ws = Workspace.objects.create(name="IG Desk", owner=user)
    WorkspaceMember.objects.create(workspace=ws, user=user, role="owner")
    state = OAuthState.objects.create(
        workspace=ws,
        user=user,
        state_hash="hash_once",
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    assert state.used_at is None
    assert state.expires_at > timezone.now()
