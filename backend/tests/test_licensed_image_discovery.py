"""
Regression tests for automatic licensed news image discovery via Wikimedia Commons:
- Query building from article titles, people, places, and events
- Individual file license verification (allows CC0, public domain, CC BY only;
  rejects NC, ND, SA, fair use, missing attribution/license URL, restricted files)
- Blocks BBC, Reuters, AP, AFP, Getty, Shutterstock, Alamy, Google Images
- Blocks unrelated, non-photographic (logos/maps/flags/diagrams), and historical photos
- Workspace explicit opt-in (`auto_approve_verified_cc_images`) with Owner/Admin confirmation
- Never auto-approves publisher/RSS/OG images even if model flags are tampered with
- Preserves text-only approval, human approvals, invalidation on photo change, and AuditLog
- Exposes verified Wikimedia attribution, source page URL, and license URL to Reel workers

Run in Django test environment with isolated test DB:
  pytest backend/tests/test_licensed_image_discovery.py -v
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.analytics.models import AuditLog
from apps.news.models import NewsArticle
from apps.news.rights import apply_image_change_invalidation, get_article_effective_rights_status
from apps.news.wikimedia import (
    build_wikimedia_search_queries,
    discover_and_apply_licensed_image,
    evaluate_wikimedia_candidate_relevance,
    verify_wikimedia_license,
)
from apps.videos.models import VideoProject, VideoScene
from apps.workspaces.models import Workspace, WorkspaceMember


def _make_wikimedia_page(
    *,
    title: str = "File:Chennai Marina Beach Sunrise 2026.jpg",
    image_url: str = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Chennai_Marina_Beach_2026.jpg",
    desc_url: str = "https://commons.wikimedia.org/wiki/File:Chennai_Marina_Beach_Sunrise_2026.jpg",
    mime: str = "image/jpeg",
    width: int = 1600,
    height: int = 1066,
    license_short: str = "CC BY 4.0",
    license_code: str = "cc-by-4.0",
    license_url: str = "https://creativecommons.org/licenses/by/4.0/",
    usage_terms: str = "Creative Commons Attribution 4.0",
    copyrighted: str = "True",
    restrictions: str = "",
    artist: str = "Arun Kumar",
    credit: str = "Own work",
    description: str = "Chennai Marina Beach coastal walkway during sunrise event in 2026.",
    categories: str = "Chennai|Marina Beach|Tamil Nadu",
    date_original: str = "",
) -> dict:
    year = timezone.now().year
    return {
        "pageid": 987654,
        "title": title,
        "imageinfo": [
            {
                "url": image_url,
                "descriptionurl": desc_url,
                "mime": mime,
                "width": width,
                "height": height,
                "timestamp": f"{year}-06-10T08:00:00Z",
                "extmetadata": {
                    "LicenseShortName": {"value": license_short},
                    "License": {"value": license_code},
                    "LicenseUrl": {"value": license_url},
                    "UsageTerms": {"value": usage_terms},
                    "Copyrighted": {"value": copyrighted},
                    "Restrictions": {"value": restrictions},
                    "Artist": {"value": artist},
                    "Credit": {"value": credit},
                    "ImageDescription": {"value": description},
                    "ObjectName": {"value": title.replace("File:", "").replace(".jpg", "")},
                    "Categories": {"value": categories},
                    "DateTimeOriginal": {"value": date_original or f"{year}-06-09"},
                },
            }
        ],
    }


def _make_workspace_and_article(
    *,
    auto_discover: bool = True,
    auto_approve: bool = False,
    title: str = "Chennai Marina Beach hosts coastal cleanup drive",
    image_url: str = "",
    image_rights_status: str = "missing",
    text_only_approved: bool = False,
) -> tuple[User, Workspace, NewsArticle]:
    owner = User.objects.create_user(
        email=f"lic-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name=f"Licensed Desk {uuid.uuid4().hex[:4]}",
        owner=owner,
        automation_mode=Workspace.AutomationMode.APPROVAL,
        auto_discover_licensed_images=auto_discover,
        auto_approve_verified_cc_images=auto_approve,
        preferred_languages=["en"],
    )
    WorkspaceMember.objects.create(workspace=ws, user=owner, role=WorkspaceMember.Role.OWNER)
    art = NewsArticle.objects.create(
        workspace=ws,
        title=title,
        canonical_url=f"https://example.org/news/{uuid.uuid4().hex}",
        content_hash=uuid.uuid4().hex,
        publisher_name="Example News",
        excerpt="Volunteers gathered at Chennai Marina Beach for the annual cleanup event.",
        category="india",
        region="Chennai / Tamil Nadu",
        language="en",
        published_at=timezone.now() - timedelta(hours=2),
        image_url=image_url,
        image_rights_status=image_rights_status,
        text_only_approved=text_only_approved,
    )
    return owner, ws, art


def test_build_wikimedia_search_queries_extracts_entities():
    queries = build_wikimedia_search_queries(
        title="ISRO launches Chandrayaan Mission from Sriharikota",
        excerpt="Scientists at Satish Dhawan Space Centre confirmed launch.",
        region="India / Andhra Pradesh",
    )
    assert queries
    joined = " | ".join(queries).lower()
    assert "chandrayaan" in joined or "sriharikota" in joined or "isro" in joined


def test_verify_wikimedia_license_allows_cc0_pd_and_cc_by():
    # CC BY 4.0 with photographer and valid URL
    res_ccby = verify_wikimedia_license(_make_wikimedia_page())
    assert res_ccby["ok"] is True
    assert res_ccby["license_type"] == "cc_by"
    assert "Arun Kumar" in res_ccby["attribution"]
    assert res_ccby["license_url"] == "https://creativecommons.org/licenses/by/4.0/"

    # CC0
    res_cc0 = verify_wikimedia_license(
        _make_wikimedia_page(
            license_short="CC0",
            license_code="cc0",
            license_url="https://creativecommons.org/publicdomain/zero/1.0/",
            usage_terms="Creative Commons Zero, Public Domain Dedication",
            copyrighted="False",
            artist="",
        )
    )
    assert res_cc0["ok"] is True
    assert res_cc0["license_type"] == "cc0"

    # Public Domain
    res_pd = verify_wikimedia_license(
        _make_wikimedia_page(
            license_short="Public domain",
            license_code="pd-usgov",
            license_url="https://creativecommons.org/publicdomain/mark/1.0/",
            usage_terms="Public domain",
            copyrighted="False",
            artist="Government Press Bureau",
        )
    )
    assert res_pd["ok"] is True
    assert res_pd["license_type"] == "public_domain"


def test_verify_wikimedia_license_rejects_disallowed_licenses_and_agencies():
    # ShareAlike (not auto-approved)
    assert verify_wikimedia_license(
        _make_wikimedia_page(
            license_short="CC BY-SA 4.0",
            license_code="cc-by-sa-4.0",
            license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        )
    )["ok"] is False

    # NonCommercial
    assert verify_wikimedia_license(
        _make_wikimedia_page(
            license_short="CC BY-NC 4.0",
            license_code="cc-by-nc-4.0",
            license_url="https://creativecommons.org/licenses/by-nc/4.0/",
        )
    )["ok"] is False

    # CC BY missing photographer attribution
    assert verify_wikimedia_license(_make_wikimedia_page(artist="Unknown author"))["ok"] is False

    # Blocked publishers / agencies
    for agency in ("BBC News", "Reuters", "Associated Press", "Google Images", "Getty Images"):
        bad = verify_wikimedia_license(_make_wikimedia_page(credit=f"Photo via {agency}"))
        assert bad["ok"] is False, f"Should have blocked {agency}"

    # Trademark restriction
    assert verify_wikimedia_license(_make_wikimedia_page(restrictions="trademark"))["ok"] is False

    # SVG non-photo
    assert verify_wikimedia_license(
        _make_wikimedia_page(title="File:Logo.svg", mime="image/svg+xml")
    )["ok"] is False


def test_relevance_rejects_historical_and_unrelated_and_non_photo_images():
    now_dt = timezone.now()
    current_page = verify_wikimedia_license(_make_wikimedia_page())
    ok_rel = evaluate_wikimedia_candidate_relevance(
        current_page,
        article_title="Chennai Marina Beach hosts coastal cleanup drive",
        article_published_at=now_dt,
        query_used="Chennai Marina Beach",
    )
    assert ok_rel["relevant"] is True
    assert ok_rel["current_event_safe"] is True

    # Historical capture year (1995) rejected for current event
    old_page = verify_wikimedia_license(
        _make_wikimedia_page(
            title="File:Chennai Marina Beach 1995.jpg",
            date_original="1995-04-12",
            description="Archive photo of Chennai Marina Beach in 1995.",
        )
    )
    old_rel = evaluate_wikimedia_candidate_relevance(
        old_page,
        article_title="Chennai Marina Beach hosts coastal cleanup drive",
        article_published_at=now_dt,
        query_used="Chennai Marina Beach",
    )
    assert old_rel["current_event_safe"] is False

    # Unrelated photo rejected
    unrel_page = verify_wikimedia_license(
        _make_wikimedia_page(
            title="File:Swiss Alps Mountain Glacier.jpg",
            description="Snow covered mountain glacier in Switzerland.",
            categories="Alps|Switzerland|Glaciers",
        )
    )
    unrel = evaluate_wikimedia_candidate_relevance(
        unrel_page,
        article_title="Chennai Marina Beach hosts coastal cleanup drive",
        article_published_at=now_dt,
        query_used="Chennai Marina Beach",
    )
    assert unrel["relevant"] is False

    # Non-photo map/logo rejected
    map_page = verify_wikimedia_license(
        _make_wikimedia_page(
            title="File:Map of Chennai Marina Beach.jpg",
            description="Map showing Chennai Marina Beach coastline.",
        )
    )
    map_rel = evaluate_wikimedia_candidate_relevance(
        map_page,
        article_title="Chennai Marina Beach hosts coastal cleanup drive",
        article_published_at=now_dt,
        query_used="Chennai Marina Beach",
    )
    assert map_rel["relevant"] is False


@pytest.mark.django_db
def test_discovery_respects_workspace_opt_in_and_saves_audit_evidence():
    page = _make_wikimedia_page()
    fake_meta = {
        "final_url": page["imageinfo"][0]["url"],
        "width": 1600,
        "height": 1066,
        "content_type": "image/jpeg",
        "size_bytes": 182400,
    }

    # 1. Default workspace (auto_approve_verified_cc_images=False) => discovered_pending
    _, ws_pending, art_pending = _make_workspace_and_article(auto_approve=False)
    with patch("apps.news.wikimedia.search_wikimedia_commons", return_value=([page], "")), patch(
        "apps.ai_agents.services.validate_and_inspect_remote_image",
        return_value=(True, fake_meta, b"fake", ""),
    ):
        res_pending = discover_and_apply_licensed_image(art_pending)
    art_pending.refresh_from_db()
    assert res_pending["status"] == "discovered_pending"
    assert res_pending["auto_approved"] is False
    assert art_pending.image_auto_approved is False
    assert art_pending.image_source == "wikimedia_commons"
    assert art_pending.image_source_page_url.startswith("https://commons.wikimedia.org/")
    assert art_pending.image_license_url == "https://creativecommons.org/licenses/by/4.0/"
    assert get_article_effective_rights_status(art_pending) == "rights_pending"
    assert AuditLog.objects.filter(
        workspace=ws_pending,
        target_id=str(art_pending.id),
        action="news_image_discovered_wikimedia",
    ).exists()

    # 2. Opt-in workspace (auto_approve_verified_cc_images=True) => auto_approved & Reel synced
    _, ws_auto, art_auto = _make_workspace_and_article(auto_approve=True)
    vp = VideoProject.objects.create(
        workspace=ws_auto,
        title="Auto Licensed Reel",
        language="en",
    )
    vp.source_articles.add(art_auto)
    scene = VideoScene.objects.create(
        project=vp,
        order_index=1,
        source_article=art_auto,
        headline=art_auto.title,
        narration_text="Narration",
    )
    with patch("apps.news.wikimedia.search_wikimedia_commons", return_value=([page], "")), patch(
        "apps.ai_agents.services.validate_and_inspect_remote_image",
        return_value=(True, fake_meta, b"fake", ""),
    ):
        res_auto = discover_and_apply_licensed_image(art_auto)
    art_auto.refresh_from_db()
    scene.refresh_from_db()
    assert res_auto["status"] == "auto_approved"
    assert res_auto["auto_approved"] is True
    assert art_auto.image_auto_approved is True
    assert art_auto.image_rights_status == "approved"
    assert get_article_effective_rights_status(art_auto) == "authorized"
    assert "Arun Kumar" in scene.source_credit
    assert AuditLog.objects.filter(
        workspace=ws_auto,
        target_id=str(art_auto.id),
        action="news_image_auto_approved_licensed",
    ).exists()

    # 3. Changing image invalidates auto-approval & clears Wikimedia verification metadata
    inv_fields = apply_image_change_invalidation(
        art_auto,
        new_image_url="https://ichef.bbci.co.uk/news/1024/photo.jpg",
        new_source="og_image",
        credit="BBC News",
    )
    art_auto.save(update_fields=inv_fields + ["updated_at"])
    art_auto.refresh_from_db()
    assert art_auto.image_auto_approved is False
    assert art_auto.image_source_page_url == ""
    assert art_auto.image_license_url == ""
    assert art_auto.image_verification_evidence == {}
    assert get_article_effective_rights_status(art_auto) == "rights_pending"


@pytest.mark.django_db
def test_bbc_or_unverified_publisher_image_can_never_auto_approve():
    _, _, art = _make_workspace_and_article(
        auto_approve=True,
        image_url="https://ichef.bbci.co.uk/news/1024/sample.jpg",
        image_rights_status="approved",
    )
    # Even if someone tampered with DB flags claiming auto-approval on a BBC URL
    art.image_source = "og_image"
    art.image_auto_approved = True
    art.image_license_type = "cc_by"
    art.image_credit = "BBC"
    art.image_license_url = "https://creativecommons.org/licenses/by/4.0/"
    art.image_source_page_url = "https://www.bbc.com/news/world-123"
    art.image_permission_evidence = "https://www.bbc.com/news/world-123"
    art.image_rights_approved_at = timezone.now()
    art.image_verification_evidence = {
        "provider": "wikimedia_commons",
        "license_verified": True,
        "relevance_verified": True,
        "current_event_safe": True,
        "attribution_verified": True,
    }
    art.save()
    assert get_article_effective_rights_status(art) == "rights_pending"


@pytest.mark.django_db
def test_text_only_and_human_approved_articles_are_never_overwritten():
    owner, _, art_to = _make_workspace_and_article(auto_approve=True, text_only_approved=True)
    res_to = discover_and_apply_licensed_image(art_to)
    assert res_to["status"] == "skipped_text_only"

    _, _, art_human = _make_workspace_and_article(
        auto_approve=True,
        image_url="https://res.cloudinary.com/demo/image/upload/v1/owned.jpg",
        image_rights_status="approved",
    )
    art_human.image_source = "manual_upload"
    art_human.image_license_type = "owned"
    art_human.image_credit = "Newsroom Photographer"
    art_human.image_permission_evidence = "Internal shoot #102"
    art_human.image_rights_approved_by = owner
    art_human.image_rights_approved_at = timezone.now()
    art_human.image_auto_approved = False
    art_human.save()
    res_human = discover_and_apply_licensed_image(art_human)
    assert res_human["status"] == "skipped_already_approved"


@pytest.mark.django_db
def test_workspace_policy_endpoint_requires_owner_and_explicit_confirmation():
    owner, ws, _ = _make_workspace_and_article(auto_approve=False)
    editor = User.objects.create_user(
        email=f"ed-{uuid.uuid4().hex[:8]}@example.com",
        password="StrongPassword!123",
    )
    WorkspaceMember.objects.create(workspace=ws, user=editor, role=WorkspaceMember.Role.EDITOR)

    client = APIClient()
    # Editor forbidden
    client.force_authenticate(user=editor)
    r_forbidden = client.post(
        f"/api/v1/workspaces/{ws.id}/set_licensed_image_policy/",
        {"auto_approve_verified_cc_images": True, "confirmed": True},
        format="json",
    )
    assert r_forbidden.status_code == 403

    # Owner generic PATCH cannot silently enable auto_approve_verified_cc_images
    client.force_authenticate(user=owner)
    r_patch = client.patch(
        f"/api/v1/workspaces/{ws.id}/",
        {"auto_approve_verified_cc_images": True},
        format="json",
    )
    assert r_patch.status_code == 200
    ws.refresh_from_db()
    assert ws.auto_approve_verified_cc_images is False

    # Owner without confirmed=true rejected
    r_unconfirmed = client.post(
        f"/api/v1/workspaces/{ws.id}/set_licensed_image_policy/",
        {"auto_approve_verified_cc_images": True},
        format="json",
    )
    assert r_unconfirmed.status_code == 400

    # Owner with confirmed=true succeeds and logs AuditLog
    r_ok = client.post(
        f"/api/v1/workspaces/{ws.id}/set_licensed_image_policy/",
        {"auto_approve_verified_cc_images": True, "confirmed": True},
        format="json",
    )
    assert r_ok.status_code == 200
    ws.refresh_from_db()
    assert ws.auto_approve_verified_cc_images is True
    assert AuditLog.objects.filter(
        workspace=ws,
        action="workspace_licensed_image_policy_updated",
    ).exists()
