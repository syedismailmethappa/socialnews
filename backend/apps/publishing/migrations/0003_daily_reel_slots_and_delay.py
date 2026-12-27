# Generated manually for DailyReelSlot and ScheduledPost delay tracking (additive)

import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0005_newsarticle_licensed_image_metadata"),
        ("publishing", "0002_scheduledpost_container_status_and_more"),
        ("videos", "0001_initial"),
        ("workspaces", "0003_workspace_daily_reel_schedule"),
    ]

    operations = [
        migrations.AddField(
            model_name="scheduledpost",
            name="actual_published_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="scheduledpost",
            name="publish_delay_seconds",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="DailyReelSlot",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("slot_date_ist", models.DateField(db_index=True)),
                (
                    "batch",
                    models.CharField(
                        choices=[("morning", "Morning batch"), ("evening", "Evening batch")],
                        db_index=True,
                        max_length=16,
                    ),
                ),
                ("slot_index", models.PositiveSmallIntegerField()),
                ("slot_time_ist", models.CharField(max_length=5)),
                ("scheduled_for", models.DateTimeField(db_index=True)),
                ("idempotency_key", models.CharField(max_length=128, unique=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("preparing", "Preparing"),
                            ("rendering", "Rendering"),
                            ("awaiting_review", "Awaiting review"),
                            ("ready", "Ready to publish"),
                            ("container_ready", "IG container ready"),
                            ("publishing", "Publishing"),
                            ("published", "Published"),
                            ("skipped", "Skipped"),
                            ("failed", "Failed"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=24,
                    ),
                ),
                ("skip_or_error_reason", models.TextField(blank=True)),
                ("actual_published_at", models.DateTimeField(blank=True, null=True)),
                ("publish_delay_seconds", models.IntegerField(blank=True, null=True)),
                (
                    "article",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="daily_reel_slots",
                        to="news.newsarticle",
                    ),
                ),
                (
                    "draft",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="daily_reel_slots",
                        to="publishing.contentdraft",
                    ),
                ),
                (
                    "scheduled_post",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="daily_reel_slots",
                        to="publishing.scheduledpost",
                    ),
                ),
                (
                    "video_project",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="daily_reel_slots",
                        to="videos.videoproject",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="daily_reel_slots",
                        to="workspaces.workspace",
                    ),
                ),
            ],
            options={
                "db_table": "np_daily_reel_slots",
                "ordering": ["slot_date_ist", "slot_index"],
            },
        ),
        migrations.AddIndex(
            model_name="dailyreelslot",
            index=models.Index(fields=["workspace", "slot_date_ist", "status"], name="np_daily_re_workspa_f2a8c3_idx"),
        ),
        migrations.AddIndex(
            model_name="dailyreelslot",
            index=models.Index(fields=["status", "scheduled_for"], name="np_daily_re_status_4d9e1b_idx"),
        ),
        migrations.AddConstraint(
            model_name="dailyreelslot",
            constraint=models.UniqueConstraint(
                fields=("workspace", "slot_date_ist", "slot_time_ist"),
                name="uniq_daily_reel_slot_time",
            ),
        ),
        migrations.AddConstraint(
            model_name="dailyreelslot",
            constraint=models.UniqueConstraint(
                condition=models.Q(("article__isnull", False), models.Q(("status", "skipped"), _negated=True)),
                fields=("workspace", "slot_date_ist", "article"),
                name="uniq_daily_reel_slot_article",
            ),
        ),
    ]
