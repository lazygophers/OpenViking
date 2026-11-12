# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Queue worker runtime configuration."""

from pydantic import BaseModel, Field

from openviking_cli.utils.config.runtime_field import RESTART_REQUIRED


class QueueWorkerConfig(BaseModel):
    """Runtime limits for one queue worker."""

    max_concurrent: int = Field(
        json_schema_extra=RESTART_REQUIRED,
        default=4,
        gt=0,
        description="Maximum number of jobs processed concurrently",
    )


class AddResourceQueueWorkerConfig(QueueWorkerConfig):
    """Runtime limits for add-resource queue workers."""

    file_operation_concurrency: int = Field(
        default=16,
        gt=0,
        description="Maximum concurrent file-level commit and comparison operations within one add-resource job",
    )

    file_vectorization_concurrency: int = Field(
        default=8,
        gt=0,
        description="Maximum number of files read, prepared, and enqueued concurrently within one vectors-only job",
    )


class QueueWorkersConfig(BaseModel):
    """Runtime limits for QueueFS consumers."""

    external_parse: QueueWorkerConfig = Field(
        default_factory=QueueWorkerConfig,
        description="Concurrency for ExternalParse queue tasks (add-resource jobs delegated to the external parser API).",
    )
    add_resource: AddResourceQueueWorkerConfig = Field(
        default_factory=AddResourceQueueWorkerConfig,
        description="Concurrency for AddResource queue tasks (files ingested by the built-in parse pipeline).",
    )
    reindex: QueueWorkerConfig = Field(
        default_factory=QueueWorkerConfig,
        description="Concurrency for Reindex queue tasks (durable admin reindex requests over existing resources).",
    )
    session_commit: QueueWorkerConfig = Field(
        default_factory=lambda: QueueWorkerConfig(max_concurrent=8),
        description="Concurrency for SessionCommit queue tasks (restart-safe session Phase-2 commit).",
    )
    external_task: QueueWorkerConfig = Field(
        default_factory=lambda: QueueWorkerConfig(max_concurrent=10),
        description="Concurrency for ExternalTask queue tasks (durable async tasks owned by external services).",
    )
