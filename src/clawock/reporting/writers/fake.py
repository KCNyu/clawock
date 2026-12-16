"""Deterministic writer for tests: no model, no subprocess."""

from __future__ import annotations

import json

from .base import (
    NormalizedUsage,
    WriteRequest,
    WriterCapabilities,
    WriterDraft,
)


class FakeWriter:
    name = "fake"
    capabilities = WriterCapabilities(
        single_shot=True,
        single_shot_revise=True,
        provider_family="fake",
        supports_system_prompt_override=True,
        supports_session_resume=True,
        supports_standard_mode_retry=True,
        default_call_timeout_s=30,
    )

    def _draft(self, request: WriteRequest, text: str, session: str) -> WriterDraft:
        request.prose_out.parent.mkdir(parents=True, exist_ok=True)
        request.prose_out.write_text(text, encoding="utf-8")
        refs = request.options.get("refs")
        if refs:
            request.data_refs_out.write_text(
                json.dumps({"ids": list(refs)}), encoding="utf-8"
            )
        usage = {"totalTokens": 1}
        return WriterDraft(
            prose_path=request.prose_out,
            data_refs_path=request.data_refs_out if refs else None,
            session=session,
            usage=usage,
            model="fake",
            normalized_usage=NormalizedUsage.from_raw(usage, turns=1, tool_calls=0, model="fake"),
            capabilities=self.capabilities,
        )

    def generate(self, request: WriteRequest) -> WriterDraft:
        return self._draft(request, str(request.options.get("prose", "OK\n")), "fake-1")

    def revise(
        self, request: WriteRequest, draft: WriterDraft, issues: list[dict]
    ) -> WriterDraft:
        text = str(
            request.options.get(
                "revised_prose", draft.prose_path.read_text(encoding="utf-8")
            )
        )
        return self._draft(request, text, draft.session)
