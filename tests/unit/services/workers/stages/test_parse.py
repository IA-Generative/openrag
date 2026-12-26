import pytest
from core.indexing.parsers.document_parser import DocumentParser
from core.models.document import Document, DocumentType, ProcessedDocument, TextBlock
from core.utils.exceptions import ParseTimeoutError
from services.workers.stages.parse import parse_stage


class FakeParser(DocumentParser):
    def __init__(self, output: ProcessedDocument | None = None, error: Exception | None = None) -> None:
        self.output = output
        self.error = error
        self.seen_documents: list[Document] = []

    async def parse(self, document: Document) -> ProcessedDocument:
        self.seen_documents.append(document)
        if self.error is not None:
            raise self.error
        assert self.output is not None
        return self.output

    def supported_types(self) -> list[str]:
        return [DocumentType.TEXT.value]


@pytest.mark.asyncio
async def test_parse_stage_mutates_row_with_processed_document_and_scrubs_credentials():
    document = Document(id="doc-1", filename="note.txt", content_type=DocumentType.TEXT, text="hello")
    processed = ProcessedDocument(
        document_id="doc-1",
        text_blocks=[TextBlock(text="hello", page_number=1)],
        metadata={"file_id": "file-1"},
        page_count=1,
    )
    parser = FakeParser(output=processed)
    row = {
        "document": document,
        "credentials": {"api_key": "secret"},
        "token": "secret-token",
    }

    result = await parse_stage(row, parser)

    assert result is row
    assert parser.seen_documents == [document]
    assert row["processed_document"] == processed
    assert row["stage"] == "parsed"
    assert "error" not in row
    assert "credentials" not in row
    assert "token" not in row


@pytest.mark.asyncio
async def test_parse_stage_marks_error_and_scrubs_credentials_when_parser_fails():
    document = Document(id="doc-1", filename="note.txt", content_type=DocumentType.TEXT, text="hello")
    row = {"document": document, "api_key": "secret"}

    with pytest.raises(ValueError, match="parse failed"):
        await parse_stage(row, FakeParser(error=ValueError("parse failed")))

    assert row["stage"] == "parse_failed"
    assert row["error"] == "parse failed"
    assert "api_key" not in row


@pytest.mark.asyncio
async def test_parse_stage_times_out_a_wedged_parse_and_reports_the_file():
    """A slow/wedged parse must fail *that* file (with a descriptive, non-empty
    error naming the file) instead of hanging the pipeline indefinitely (#571)."""
    import asyncio

    class _WedgedParser(DocumentParser):
        async def parse(self, document: Document) -> ProcessedDocument:
            await asyncio.sleep(10)  # longer than the stage timeout
            raise AssertionError("should have timed out")

        def supported_types(self) -> list[str]:
            return [DocumentType.TEXT.value]

    document = Document(id="doc-1", filename="wedged.pdf", content_type=DocumentType.TEXT, text="x")
    row = {"document": document, "token": "secret"}

    # Its own class, so classify_failure calls it parse_timeout (#1536); still a TimeoutError.
    with pytest.raises(ParseTimeoutError, match=r"parse timed out after 0.05s for 'wedged.pdf'"):
        await parse_stage(row, _WedgedParser(), timeout=0.05)

    assert row["stage"] == "parse_failed"
    assert row["error"] == "parse timed out after 0.05s for 'wedged.pdf'"
    assert "token" not in row


@pytest.mark.asyncio
async def test_parse_stage_requires_document_in_row():
    row = {"api_key": "secret"}

    with pytest.raises(ValueError, match="document"):
        await parse_stage(row, FakeParser())

    assert row["stage"] == "parse_failed"
    assert row["error"] == "parse_stage row must contain a Document under 'document'"
    assert "api_key" not in row


@pytest.mark.asyncio
async def test_parse_stage_surfaces_internal_timeout_when_no_outer_bound():
    """With timeout=None, a TimeoutError raised inside the parser is internal —
    it must surface as-is (not be relabeled or crash formatting None)."""
    document = Document(id="doc-1", filename="x.pdf", content_type=DocumentType.TEXT, text="hi")
    row = {"document": document}

    with pytest.raises(TimeoutError, match="internal parser timeout"):
        await parse_stage(row, FakeParser(error=TimeoutError("internal parser timeout")), timeout=None)

    assert row["stage"] == "parse_failed"
    assert row["error"] == "internal parser timeout"


@pytest.mark.asyncio
async def test_parse_stage_keeps_a_parser_timeout_that_fired_before_its_bound():
    """A pooled parser raises its own TimeoutError (a pool deadline, a Marker
    child's limit) well inside the stage bound. Its message names the real
    cause, so the stage must not swap it for a bound that never expired."""
    document = Document(id="doc-1", filename="f.pdf", content_type=DocumentType.TEXT, text="hi")
    row = {"document": document}
    error = TimeoutError("MarkerLoader PDF loading (f.pdf) failed: TimeoutError: MarkerPool PDF (f.pdf) timed out")

    with pytest.raises(TimeoutError) as raised:
        await parse_stage(row, FakeParser(error=error), timeout=3600)

    assert raised.value is error
    assert not isinstance(raised.value, ParseTimeoutError)
    assert row["error"] == str(error)


@pytest.mark.asyncio
async def test_parse_stage_records_how_the_document_was_parsed():
    document = Document(id="d", filename="scan.pdf", content_type=DocumentType.PDF)
    processed = ProcessedDocument(
        document_id="d", page_count=1, parse_info={"backend": "marker", "ocr": True, "ocr_fallback": True}
    )
    row = {"document": document}

    await parse_stage(row, FakeParser(output=processed))

    assert row["parse"] == {"backend": "marker", "ocr": True, "ocr_fallback": True}
    assert "degraded_stages" not in row


@pytest.mark.asyncio
async def test_parse_stage_degrades_a_file_whose_ocr_lost_pages():
    document = Document(id="d", filename="scan.pdf", content_type=DocumentType.PDF)
    processed = ProcessedDocument(
        document_id="d",
        page_count=5,
        parse_info={"backend": "pdf_client", "ocr": True, "pages": 5, "failed_pages": 2},
    )
    row = {"document": document}

    await parse_stage(row, FakeParser(output=processed))

    assert row["degraded_stages"] == {"parse": "OCR lost 2/5 pages"}


@pytest.mark.asyncio
async def test_parse_stage_degrades_a_truncated_spreadsheet():
    document = Document(id="d", filename="gros.xlsx", content_type=DocumentType.SPREADSHEET)
    info = {"truncated": True, "rows_kept": 10000, "rows_total": 20001}
    processed = ProcessedDocument(
        document_id="d", page_count=1, parse_info={"backend": "spreadsheet", "spreadsheet": info}
    )
    row = {"document": document}

    await parse_stage(row, FakeParser(output=processed))

    assert row["degraded_stages"] == {"parse": "spreadsheet truncated: kept 10000 of 20001 rows"}
    assert row["parse"]["spreadsheet"]["truncated"] is True
