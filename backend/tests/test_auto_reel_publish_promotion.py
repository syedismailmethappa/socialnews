"""
End-to-end regression tests for automatic rolling 24/7 Tamil Reel publishing authorization,
deferred job promotion, claim-time safety, stale missed-cycle skipping, and 3-post cycle throughput.

Production scenario verified:
- 07:33 IST: 08:00 Reel finishes rendering before scheduled_for -> pub:<sched.id> job created with
  dry_run=True, live_publish_authorized=False, deferred_until_due=True, explicit_dry_run=False.
- 08:05 IST & 08:10 IST: Companion image posts are scheduled for the same cycle.
- 08:43 IST: Delayed scheduled publishing run executes:
  - Must NOT publish before scheduled_for (UTC).
  - Must promote the eligible 08:00 Reel job to dry_run=False, live_publish_authorized=True even if
    claim_next_job runs directly without sync_due_scheduled_publish_jobs having synced it first.
  - Must publish all 3 posts (08:00 Reel, 08:05 Image, 08:10 Image) in a single run with
    MAX_PUBLISH_PER_RUN=3 and zero duplicates.
  - Must NEVER promote or lease explicit_dry_run=True manual/test jobs.
  - Must skip/cancel stale missed cycles (e.g., 06:00 IST) instead of republishing them.
  - Must not let a skipped dry-run item consume a live publishing slot in publishing_worker.py.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
import requests
from django.test import override_settings

from apps.accounts.models import User
from apps.automation.models import AutomationJob
from apps.automation.services import claim_next_job
from apps.instagram.models import InstagramAccount
from apps.media.models import MediaAsset
from apps.news.models import NewsArticle
from apps.publishing.daily_reels import (
    ensure_daily_reel_slots,
    sync_slot_after_render,
)
from apps.publishing.models import ContentDraft, DailyReelSlot, PublishedPost
from apps.publishing.scheduler import (
    ensure_publish_job_for_scheduled_post,
    sync_due_scheduled_publish_jobs,
)
from apps.sources.models import NewsSource
from apps.videos.models import VideoProject
from apps.workspaces.models import Workspace, WorkspaceMember

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from workers.publishing_worker import DEFAULT_MAX_PUBLISH_PER_RUN, run_worker

IST_OFFSET = timedelta(hours=5, minutes=30)


def _ist(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    return datetime(y, m, d, hh, mm, 0, tzinfo=dt_timezone.utc) - IST_OFFSET


def _make_response(status_code: int, payload: dict | None = None, content_type: str = "application/json") -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp.headers["Content-Type"] = content_type
    resp._content = json.dumps(payload or {}).encode("utf-8") if content_type == "application/json" else b"ok"
    resp._content_consumed = True
    return resp


def _setup_workspace() -> tuple[Workspace, NewsSource, InstagramAccount, User]:
    owner = User.objects.create_user(
        email=f"reelpub-{uuid.uuid4().hex[:8]}@ismanews.test",
        password="StrongPassword!123",
    )
    ws = Workspace.objects.create(
        name=f"IsmaNEWS Auto {uuid.uuid4().hex[:6]}",
        owner=owner,
        automation_mode=Workspace.AutomationMode.AUTOMATIC,
        automation_paused=False,
        auto_approve_verified_content=True,
        auto_24_7_enabled=True,
        auto_reel_pipeline_enabled=True,
        auto_prepare_ig_containers=True,
        schedule_mode=Workspace.ScheduleMode.ROLLING_24_7,
        cycle_interval_minutes=120,
        cycle_start_time_ist="00:00",
        image_post_offset_1_minutes=5,
        image_post_offset_2_minutes=10,
        max_missed_cycles_per_tick=1,
        preferred_languages=["ta"],
    )
    WorkspaceMember.objects.create(user=owner, workspace=ws, role=WorkspaceMember.Role.OWNER)
    src = NewsSource.objects.create(
        workspace=ws,
        name="IsmaNEWS Wire",
        url=f"https://example.org/{uuid.uuid4().hex[:6]}/rss.xml",
        source_type=NewsSource.SourceType.RSS,
        language="ta",
        enabled=True,
    )
    account = InstagramAccount.objects.create(
        workspace=ws,
        ig_user_id=f"178414{uuid.uuid4().int % 10**10:010d}",
        username=f"ismanews_{uuid.uuid4().hex[:6]}",
        login_mode=InstagramAccount.LoginMode.FACEBOOK_LOGIN,
        token_expires_at=None,
        granted_scopes=["instagram_content_publish", "instagram_basic"],
        can_publish=True,
        status=InstagramAccount.Status.CONNECTED,
    )
    account.set_access_token("EAABsbCS1iHgBA999888777TESTSYSTEMUSERTOKEN123456")
    account.save(update_fields=["encrypted_access_token", "updated_at"])
    return ws, src, account, owner


def _make_article(ws: Workspace, src: NewsSource, title: str, when_utc: datetime) -> NewsArticle:
    return NewsArticle.objects.create(
        workspace=ws,
        primary_source=src,
        title=f"தமிழ் செய்தி: {title}",
        canonical_url=f"https://news.example.org/{uuid.uuid4().hex[:10]}",
        content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        publisher_name="Verified Wire",
        excerpt=f"முக்கிய தமிழ் செய்தி விவரங்கள்: {title}",
        language="ta",
        category="Tamil Nadu",
        published_at=when_utc,
        verification_status=NewsArticle.VerificationStatus.MULTIPLE_SOURCES,
        editorial_status=NewsArticle.EditorialStatus.PENDING,
        is_sensitive=False,
        is_duplicate=False,
        image_url="",
        image_rights_status=NewsArticle.ImageRightsStatus.TEXT_ONLY_APPROVED,
        text_only_approved=True,
        rank_score=95.0,
    )


def _make_draft_for_slot(ws: Workspace, slot: DailyReelSlot, article: NewsArticle) -> ContentDraft:
    is_reel = slot.post_type == ContentDraft.PostType.REEL
    asset = MediaAsset.objects.create(
        workspace=ws,
        title=f"{slot.post_type.upper()} Asset {slot.slot_time_ist}",
        asset_type=MediaAsset.AssetType.VIDEO if is_reel else MediaAsset.AssetType.IMAGE,
        url=(
            f"https://res.cloudinary.com/demo/video/upload/v1/reel_{uuid.uuid4().hex[:8]}.mp4"
            if is_reel
            else f"https://res.cloudinary.com/demo/image/upload/v1/img_{uuid.uuid4().hex[:8]}.png"
        ),
        storage_provider="cloudinary",
        mime_type="video/mp4" if is_reel else "image/png",
        license_name="Original Graphic Render",
    )
    if is_reel:
        vp = VideoProject.objects.create(
            workspace=ws,
            title=f"IsmaNEWS Reel {slot.slot_time_ist}",
            language="ta",
            status=VideoProject.Status.COMPLETED,
            output_media=asset,
            design_settings={"text_only_approved": True},
        )
        vp.source_articles.add(article)
        slot.video_project = vp
    slot.article = article
    slot.save(update_fields=["article", "video_project", "updated_at"])

    draft = ContentDraft.objects.create(
        workspace=ws,
        title=f"IsmaNEWS {slot.slot_time_ist} {slot.post_type}",
        post_type=slot.post_type,
        language="ta",
        caption=f"இஸ்மா தமிழ் செய்திகள் — {slot.slot_time_ist}",
        hashtags=["#IsmaNEWS", "#TamilNews"],
        status=ContentDraft.Status.DRAFT,
    )
    draft.articles.add(article)
    draft.media_assets.add(asset)
    return draft


@pytest.mark.django_db
@override_settings(
    AUTOMATION_ENABLED=True,
    ROLLING_24_7_NEWS=True,
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_AUTO_REELS_DAILY=12,
    MAX_AUTO_IMAGES_DAILY=24,
    MAX_AUTO_POSTS_DAILY=36,
    MAX_PUBLISH_PER_RUN=3,
    MAX_MISSED_CYCLES_PER_TICK=1,
)
def test_0800_reel_deferred_at_0733_promotes_and_publishes_full_cycle_at_0843():
    ws, src, account, _owner = _setup_workspace()
    target_date = date(2026, 12, 28)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)

    # Cycle 5 = 08:00 IST Reel, 08:05 IST Image, 08:10 IST Image
    cycle_0800 = [s for s in slots if s.cycle_index == 5]
    cycle_0800.sort(key=lambda s: s.scheduled_for)
    assert len(cycle_0800) == 3
    reel_slot, img1_slot, img2_slot = cycle_0800
    assert reel_slot.post_type == ContentDraft.PostType.REEL
    assert img1_slot.post_type == ContentDraft.PostType.IMAGE
    assert img2_slot.post_type == ContentDraft.PostType.IMAGE

    render_done_0733 = _ist(2026, 12, 28, 7, 33)
    delayed_run_0843 = _ist(2026, 12, 28, 8, 43)

    # 1. Reel finishes rendering early at 07:33 IST -> deferred dry_run=True job created.
    reel_art = _make_article(ws, src, "0800 Reel", render_done_0733 - timedelta(minutes=15))
    reel_draft = _make_draft_for_slot(ws, reel_slot, reel_art)
    reel_slot = sync_slot_after_render(
        reel_slot.video_project,
        reel_draft,
        slot_id=str(reel_slot.id),
        dry_run=False,
        now=render_done_0733,
    )
    assert reel_slot is not None
    assert reel_slot.status == DailyReelSlot.Status.READY
    reel_sched = reel_slot.scheduled_post
    assert reel_sched is not None

    reel_job = AutomationJob.objects.get(idempotency_key=f"pub:{reel_sched.id}")
    assert reel_job.payload["dry_run"] is True
    assert reel_job.payload["live_publish_authorized"] is False
    assert reel_job.payload["deferred_until_due"] is True
    assert reel_job.payload["explicit_dry_run"] is False

    # 2. Companion images finish at 08:05 / 08:10 IST -> live authorized immediately.
    img1_art = _make_article(ws, src, "0805 Image", render_done_0733 - timedelta(minutes=10))
    img1_draft = _make_draft_for_slot(ws, img1_slot, img1_art)
    img1_slot = sync_slot_after_render(
        None,
        img1_draft,
        slot_id=str(img1_slot.id),
        dry_run=False,
        now=img1_slot.scheduled_for + timedelta(seconds=10),
    )
    assert img1_slot is not None and img1_slot.scheduled_post is not None
    img1_job = AutomationJob.objects.get(idempotency_key=f"pub:{img1_slot.scheduled_post_id}")
    assert img1_job.payload["dry_run"] is False
    assert img1_job.payload["live_publish_authorized"] is True

    img2_art = _make_article(ws, src, "0810 Image", render_done_0733 - timedelta(minutes=5))
    img2_draft = _make_draft_for_slot(ws, img2_slot, img2_art)
    img2_slot = sync_slot_after_render(
        None,
        img2_draft,
        slot_id=str(img2_slot.id),
        dry_run=False,
        now=img2_slot.scheduled_for + timedelta(seconds=10),
    )
    assert img2_slot is not None and img2_slot.scheduled_post is not None
    img2_job = AutomationJob.objects.get(idempotency_key=f"pub:{img2_slot.scheduled_post_id}")
    assert img2_job.payload["dry_run"] is False
    assert img2_job.payload["live_publish_authorized"] is True

    # 3. Before 08:00 IST, the Reel must NOT be claimed or promoted.
    with patch("django.utils.timezone.now", return_value=render_done_0733), patch(
        "apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u
    ):
        assert claim_next_job("w-early", [AutomationJob.JobType.PUBLISH_POST]) is None

    # 4. At 08:43 IST, even if claim_next_job() runs directly without sync_due_scheduled_publish_jobs()
    #    having synced the Reel first, claim_next_job() promotes the deferred 08:00 Reel just-in-time!
    claimed_ids: list[str] = []
    with patch("django.utils.timezone.now", return_value=delayed_run_0843), patch(
        "apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u
    ):
        for _ in range(3):
            j = claim_next_job("w-0843", [AutomationJob.JobType.PUBLISH_POST])
            assert j is not None
            assert j.payload["dry_run"] is False
            assert j.payload["live_publish_authorized"] is True
            claimed_ids.append(str(j.id))

    assert claimed_ids == [str(reel_job.id), str(img1_job.id), str(img2_job.id)]
    reel_job.refresh_from_db()
    assert reel_job.payload.get("promoted_to_live_at")

    # 5. Execute all 3 via Instagram Graph API mock -> all 3 published once with zero duplicates.
    from apps.instagram.client import execute_scheduled_publish

    ig_user_id = account.ig_user_id
    media_counter = {"n": 0}
    publish_calls: list[str] = []

    def _fake_graph(method: str, url: str, **kwargs):
        del kwargs
        path = urlsplit(url).path.rstrip("/")
        m = method.upper()
        if m == "GET" and path.endswith(f"/{ig_user_id}/content_publishing_limit"):
            return _make_response(200, {"data": [{"quota_usage": 0, "config": {"quota_total": 50, "quota_duration": 86400}}]})
        if m == "POST" and path.endswith(f"/{ig_user_id}/media"):
            media_counter["n"] += 1
            return _make_response(200, {"id": f"container_{media_counter['n']}"})
        if m == "GET" and "/container_" in path:
            return _make_response(200, {"status_code": "FINISHED"})
        if m == "POST" and path.endswith(f"/{ig_user_id}/media_publish"):
            cid = f"ig_media_{len(publish_calls) + 1}"
            publish_calls.append(cid)
            return _make_response(200, {"id": cid})
        if m == "GET" and "/ig_media_" in path:
            mid = path.rsplit("/", 1)[-1]
            return _make_response(200, {"permalink": f"https://www.instagram.com/p/{mid}/"})
        raise AssertionError(f"Unexpected Graph API request: {m} {url}")

    def _fake_head(url: str, **kwargs):
        del kwargs
        ctype = "video/mp4" if ".mp4" in url else ("image/jpeg" if ".jpg" in url or ".jpeg" in url else "image/png")
        return _make_response(200, content_type=ctype)

    with patch("apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u), patch(
        "apps.instagram.client.requests.head", side_effect=_fake_head
    ), patch("apps.instagram.client.requests.request", side_effect=_fake_graph):
        for sched in (reel_sched, img1_slot.scheduled_post, img2_slot.scheduled_post):
            pub = execute_scheduled_publish(
                sched,
                worker_id="w-0843",
                dry_run=False,
                live_publish_authorized=True,
                check_schedule_time=True,
                now=delayed_run_0843,
            )
            assert pub.ig_media_id

    assert len(publish_calls) == 3
    assert PublishedPost.objects.filter(workspace=ws).count() == 3


@pytest.mark.django_db
@override_settings(
    DRY_RUN=False,
    ALLOW_LIVE_PUBLISHING=True,
    ENABLE_SCHEDULED_LIVE_PUBLISHING=True,
    MAX_MISSED_CYCLES_PER_TICK=1,
)
def test_explicit_dry_run_never_claimed_and_stale_0600_cycle_skipped():
    ws, src, _account, _owner = _setup_workspace()
    target_date = date(2026, 12, 28)
    slots = ensure_daily_reel_slots(ws, slot_date_ist=target_date)

    stale_0600_reel = next(s for s in slots if s.cycle_index == 4 and s.post_type == ContentDraft.PostType.REEL)
    curr_0800_reel = next(s for s in slots if s.cycle_index == 5 and s.post_type == ContentDraft.PostType.REEL)
    curr_0805_img = next(s for s in slots if s.cycle_index == 5 and s.post_type == ContentDraft.PostType.IMAGE)

    run_now = _ist(2026, 12, 28, 8, 43)

    s_art = _make_article(ws, src, "Stale 0600", run_now - timedelta(hours=3))
    c_art = _make_article(ws, src, "Current 0800", run_now - timedelta(hours=1))
    e_art = _make_article(ws, src, "Explicit Dry Run", run_now - timedelta(minutes=50))

    s_draft = _make_draft_for_slot(ws, stale_0600_reel, s_art)
    c_draft = _make_draft_for_slot(ws, curr_0800_reel, c_art)
    e_draft = _make_draft_for_slot(ws, curr_0805_img, e_art)

    stale_0600_reel = sync_slot_after_render(
        stale_0600_reel.video_project,
        s_draft,
        slot_id=str(stale_0600_reel.id),
        dry_run=False,
        now=stale_0600_reel.scheduled_for - timedelta(minutes=20),
    )
    curr_0800_reel = sync_slot_after_render(
        curr_0800_reel.video_project,
        c_draft,
        slot_id=str(curr_0800_reel.id),
        dry_run=False,
        now=curr_0800_reel.scheduled_for - timedelta(minutes=20),
    )
    curr_0805_img = sync_slot_after_render(
        None,
        e_draft,
        slot_id=str(curr_0805_img.id),
        dry_run=False,
        now=curr_0805_img.scheduled_for - timedelta(minutes=10),
    )
    assert stale_0600_reel is not None
    assert curr_0800_reel is not None and curr_0800_reel.scheduled_post_id is not None
    assert curr_0805_img is not None and curr_0805_img.scheduled_post is not None
    exp_sched = curr_0805_img.scheduled_post
    # Mark image post job explicitly as manual/test dry-run.
    AutomationJob.objects.filter(idempotency_key=f"pub:{exp_sched.id}").delete()
    exp_job, created, _ = ensure_publish_job_for_scheduled_post(exp_sched, now=run_now, explicit_dry_run=True)
    assert created is True
    assert exp_job is not None
    assert exp_job.payload["explicit_dry_run"] is True

    with patch("django.utils.timezone.now", return_value=run_now), patch(
        "apps.instagram.client.validate_external_url", side_effect=lambda u, allow_http=False: u
    ):
        stats = sync_due_scheduled_publish_jobs(now=run_now)
        assert stats["skipped_stale_cycles"] == 1
        assert stats["jobs_promoted"] == 1

        # Claim returns ONLY the current 08:00 Reel; explicit_dry_run is untouched and skipped.
        claimed = claim_next_job("w-test", [AutomationJob.JobType.PUBLISH_POST])
        assert claimed is not None
        assert claimed.idempotency_key == f"pub:{curr_0800_reel.scheduled_post_id}"
        assert claimed.payload["dry_run"] is False
        assert claimed.payload["live_publish_authorized"] is True
        assert claim_next_job("w-test", [AutomationJob.JobType.PUBLISH_POST]) is None
        # Even a targeted claim must never lease an explicit_dry_run preview job as a live job.
        assert claim_next_job(
            "w-test",
            [AutomationJob.JobType.PUBLISH_POST],
            scheduled_post_id=str(exp_sched.id),
        ) is None

    stale_0600_reel.refresh_from_db()
    exp_job.refresh_from_db()
    assert stale_0600_reel.status == DailyReelSlot.Status.SKIPPED
    assert exp_job.status == AutomationJob.Status.QUEUED
    assert exp_job.payload["dry_run"] is True
    assert exp_job.payload["explicit_dry_run"] is True


def test_worker_max_publish_3_completes_cycle_past_skipped_dry_run_and_preserves_default_2():
    assert DEFAULT_MAX_PUBLISH_PER_RUN == 2

    workflow_text = (REPO_ROOT / ".github" / "workflows" / "scheduled-publish.yml").read_text(encoding="utf-8")
    assert 'MAX_PUBLISH_PER_RUN: "3"' in workflow_text

    class FakeClient:
        def __init__(self, jobs):
            self.token = "SECRET_TOKEN_XYZ"
            self.jobs = list(jobs)
            self.executed: list[str] = []
            self.completed: list[tuple[str, bool]] = []

        def wake_backend(self):
            pass

        def claim_job(self, job_types, scheduled_post_id=None):
            del job_types, scheduled_post_id
            return self.jobs.pop(0) if self.jobs else None

        def heartbeat(self, job_id, progress_percent=None, status_label=None):
            pass

        def execute_job(self, job_id):
            self.executed.append(job_id)
            return {
                "succeeded": True,
                "result": {
                    "scheduled_for": "2026-12-28T02:30:00+00:00",
                    "published_at": "2026-12-28T03:13:05+00:00",
                    "permalink": f"https://www.instagram.com/p/{job_id}/",
                },
            }

        def complete(self, job_id, succeeded, result=None, error=""):
            del result, error
            self.completed.append((job_id, succeeded))

    client = FakeClient([
        {"id": "j_dry", "payload": {"scheduled_post_id": "s0", "dry_run": True, "live_publish_authorized": False}},
        {"id": "j_reel_0800", "payload": {"scheduled_post_id": "s1", "dry_run": False, "live_publish_authorized": True}},
        {"id": "j_img_0805", "payload": {"scheduled_post_id": "s2", "dry_run": False, "live_publish_authorized": True}},
        {"id": "j_img_0810", "payload": {"scheduled_post_id": "s3", "dry_run": False, "live_publish_authorized": True}},
    ])
    stats = run_worker(
        client=client,
        environ={
            "PUBLISH_EVENT_SOURCE": "schedule",
            "DRY_RUN": "false",
            "ALLOW_LIVE_PUBLISHING": "true",
            "ENABLE_SCHEDULED_LIVE_PUBLISHING": "true",
            "MAX_PUBLISH_PER_RUN": "3",
        },
    )
    assert stats["skipped_dry_run"] == 1
    assert stats["published"] == 3
    assert client.executed == ["j_reel_0800", "j_img_0805", "j_img_0810"]
