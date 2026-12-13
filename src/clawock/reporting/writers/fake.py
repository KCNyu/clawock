"""Deterministic writer for tests: no model, no subprocess."""

from __future__ import annotations

import json

from .base import WriteRequest, WriterDraft


class FakeWriter:
    name = "fake"

    def _draft(self, request: WriteRequest, text: str, session: str) -> WriterDraft:
        request.prose_out.parent.mkdir(parents=True, exist_ok=True)
        request.prose_out.write_text(text, encoding="utf-8")
        refs = request.options.get("refs")
        if refs:
            request.data_refs_out.write_text(
                json.dumps({"ids": list(refs)}), encoding="utf-8"
            )
        return WriterDraft(
            prose_path=request.prose_out,
            data_refs_path=request.data_refs_out if refs else None,
            session=session,
            usage={"totalTokens": 1},
            model="fake",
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
