"""Typed patch_note ops for MCP schema (discriminated union on ``op``).

Hosts that understand ``oneOf`` + ``discriminator`` get per-op required keys;
others still see the Field description on the ``ops`` list.

Role vocabulary (agent UX):
- **target** — required identity of a section mutation (``replace_section``;
  optional location for ``append`` / ``prepend``). Canonical wire key remains
  ``heading``; ``target`` is an accepted alias.
- **scope** — optional search bound for find/replace-style ops
  (``replace_text``). ``scope.heading`` is canonical; top-level ``heading``
  is an accepted alias (agent success rate).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _OpBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetFieldOp(_OpBase):
    op: Literal["set_field"]
    field: str
    value: Any = ""

    @model_validator(mode="before")
    @classmethod
    def _alias_path_to_field(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        path = data.pop("path", None)
        key = data.pop("key", None)
        field = data.get("field")
        if path is not None:
            if field is not None:
                _conflict(str(path), str(field), left="path", right="field")
            data["field"] = path
        elif key is not None:
            if field is not None:
                _conflict(str(key), str(field), left="key", right="field")
            data["field"] = key
        return data


class DeleteFieldOp(_OpBase):
    op: Literal["delete_field"]
    field: str


class ReplaceTextScope(_OpBase):
    heading: str | None = None
    chunk_hash: str | None = None


def _conflict(a: str, b: str, *, left: str, right: str) -> None:
    if a != b:
        raise ValueError(f"conflicting {left} and {right}: {a!r} vs {b!r}")


class ReplaceTextOp(_OpBase):
    op: Literal["replace_text"]
    find: str
    replace: str = ""
    count: int = 1
    scope: ReplaceTextScope | None = None
    # Alias for scope.heading — agents often flatten "heading" to the top level.
    heading: str | None = None
    # Alias for scope.chunk_hash — search hit → scoped replace without re-read.
    chunk_hash: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _alias_old_new_text(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        old = data.pop("old_text", None)
        if old is None:
            old = data.pop("old", None)
        new = data.pop("new_text", None)
        if new is None:
            new = data.pop("new", None)
        if old is not None:
            if data.get("find") is not None:
                _conflict(str(old), str(data["find"]), left="old_text", right="find")
            data["find"] = old
        if new is not None:
            if data.get("replace") is not None:
                _conflict(str(new), str(data["replace"]), left="new_text", right="replace")
            data["replace"] = new
        return data

    @model_validator(mode="before")
    @classmethod
    def _alias_heading_to_scope(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        top = data.get("heading")
        top_ch = data.get("chunk_hash")
        scope = data.get("scope")
        if top is None and top_ch is None:
            return data
        if scope is None:
            scope = {}
        elif not isinstance(scope, dict):
            return data
        scope = dict(scope)
        if top is not None:
            sh = scope.get("heading")
            if sh is not None:
                _conflict(str(top), str(sh), left="heading", right="scope.heading")
            scope["heading"] = top
        if top_ch is not None:
            sch = scope.get("chunk_hash")
            if sch is not None:
                _conflict(str(top_ch), str(sch), left="chunk_hash", right="scope.chunk_hash")
            scope["chunk_hash"] = top_ch
        return {**data, "scope": scope}

    @model_validator(mode="after")
    def _require_find_and_count(self) -> ReplaceTextOp:
        # Validator (not Field constraints) so the published tool schema is unchanged.
        if self.find == "":
            raise ValueError("replace_text requires a non-empty find")
        if self.count < 1:
            raise ValueError(
                f"replace_text count must be >= 1 (got {self.count}); "
                "count is the exact number of replacements, there is no replace-all value"
            )
        return self


class ReplaceSectionOp(_OpBase):
    op: Literal["replace_section"]
    heading: str | None = None
    text: str = ""
    # Alias for heading (target role).
    target: str | None = None
    chunk_hash: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _alias_target_to_heading(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        target = data.get("target")
        if target is None:
            return data
        heading = data.get("heading")
        if heading is not None:
            _conflict(str(target), str(heading), left="target", right="heading")
        return {**data, "heading": target}

    @model_validator(mode="after")
    def _require_anchor(self) -> ReplaceSectionOp:
        if not (self.heading or self.chunk_hash):
            raise ValueError(
                "replace_section requires heading|target or chunk_hash"
            )
        return self


class AppendOp(_OpBase):
    op: Literal["append"]
    text: str
    heading: str | None = None
    target: str | None = None
    chunk_hash: str | None = None
    position: Literal["start", "end"] = "end"

    @model_validator(mode="before")
    @classmethod
    def _alias_target_to_heading(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        target = data.get("target")
        if target is None:
            return data
        heading = data.get("heading")
        if heading is not None:
            _conflict(str(target), str(heading), left="target", right="heading")
        return {**data, "heading": target}


class PrependOp(_OpBase):
    op: Literal["prepend"]
    text: str
    heading: str | None = None
    target: str | None = None
    chunk_hash: str | None = None
    position: Literal["start", "end"] = "start"

    @model_validator(mode="before")
    @classmethod
    def _alias_target_to_heading(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        target = data.get("target")
        if target is None:
            return data
        heading = data.get("heading")
        if heading is not None:
            _conflict(str(target), str(heading), left="target", right="heading")
        return {**data, "heading": target}


class AppendEofOp(_OpBase):
    op: Literal["append_eof"]
    text: str


class AddItemOp(_OpBase):
    """Item for the list/table under heading; dated lists keep their order."""

    op: Literal["add_item"]
    heading: str
    item: str
    position: Literal["auto", "first", "last"] = "auto"


class InsertAfterOp(_OpBase):
    """Insert text after the line matching after."""

    op: Literal["insert_after"]
    after: str
    text: str


class PlaceOp(_OpBase):
    op: Literal["place"]
    src: str
    dst: str
    overwrite: bool = False
    fields: dict[str, Any] | None = None
    allow_cross_vault: bool = False


# --------------------------------------------------------------------------- #
# Table row ops (0.6) — row-keyed, require expected_content_hash|expected_row_hash.
# A table locator is table_id (from a search row hit) or heading (section title);
# when the note has exactly one table both may be omitted.
# --------------------------------------------------------------------------- #
class _TableOpBase(_OpBase):
    table_id: str | None = None
    heading: str | None = None
    expected_content_hash: str | None = None
    expected_row_hash: str | None = None


class UpdateCellOp(_TableOpBase):
    op: Literal["update_cell"]
    row_key: str
    column: str
    value: str = ""


class UpdateRowOp(_TableOpBase):
    op: Literal["update_row"]
    row_key: str
    columns: dict[str, Any]


class AppendRowOp(_TableOpBase):
    op: Literal["append_row"]
    row: dict[str, Any]


class DeleteRowOp(_TableOpBase):
    op: Literal["delete_row"]
    row_key: str


class ReplaceTableOp(_TableOpBase):
    op: Literal["replace_table"]
    rows: list[dict[str, Any]] | None = None
    csv: str | None = None
    # None = unset → the vault table-contract rule's ``merge`` /
    # ``allow_new_columns`` (else replace / false). A materialized default here
    # would shadow the contract, since ops are dumped with exclude_none.
    merge: Literal["replace", "append", "upsert"] | None = None
    allow_new_columns: bool | None = None


class AlterTableSchemaOp(_TableOpBase):
    op: Literal["alter_table_schema"]
    rename_columns: dict[str, str] | None = None
    add_column: str | None = None
    drop_column: str | None = None
    confirm: bool = False


PatchNoteOp = Annotated[
    Union[
        SetFieldOp,
        DeleteFieldOp,
        ReplaceTextOp,
        ReplaceSectionOp,
        AppendOp,
        PrependOp,
        AppendEofOp,
        AddItemOp,
        InsertAfterOp,
        PlaceOp,
    ],
    Field(discriminator="op"),
]

TablePatchOp = Annotated[
    Union[
        UpdateCellOp,
        UpdateRowOp,
        AppendRowOp,
        DeleteRowOp,
        ReplaceTableOp,
        AlterTableSchemaOp,
    ],
    Field(discriminator="op"),
]

PatchOp = Annotated[
    Union[
        SetFieldOp,
        DeleteFieldOp,
        ReplaceTextOp,
        ReplaceSectionOp,
        AppendOp,
        PrependOp,
        AppendEofOp,
        AddItemOp,
        InsertAfterOp,
        PlaceOp,
        UpdateCellOp,
        UpdateRowOp,
        AppendRowOp,
        DeleteRowOp,
        ReplaceTableOp,
        AlterTableSchemaOp,
    ],
    Field(discriminator="op"),
]

TABLE_OPS = frozenset(
    {"update_cell", "update_row", "append_row", "delete_row", "replace_table", "alter_table_schema"}
)

OPS_FIELD_DESC = (
    "Note/section mutators; discriminated by op (table row ops → patch_table). "
    "Keys: field/find/replace — never path/key/old/new/old_text/new_text (aliases accepted). "
    "Ops: set_field(field,value); delete_field(field); "
    "replace_text(find,replace,scope.heading|heading|chunk_hash); "
    "replace_section(heading|chunk_hash,text; target=heading alias — use replace_text to rename headings); "
    "append/prepend(text,heading|target|chunk_hash); append_eof(text); "
    "add_item(heading,item,position?): list/log item, date order kept; insert_after(after=line,text); "
    "place(src,dst,overwrite?,fields?,allow_cross_vault?)=move/copy note. "
    "Prose add → append_note. One path per call."
)

TABLE_OPS_FIELD_DESC = (
    "GFM table row mutators; discriminated by op. "
    "Locator: table_id (from search table_row hit) or heading; omit when note has one table. "
    "Concurrency: expected_content_hash|expected_row_hash from read_note(chunk_hash, format=row). "
    "Ops: update_cell(row_key,column,value); update_row(row_key,columns); "
    "append_row(row); delete_row(row_key); replace_table(rows|csv,merge?); "
    "alter_table_schema(rename_columns|add_column|drop_column, confirm?)."
)

PATCH_NOTES_ITEMS_DESC = (
    "Multi-path mode for patch_note: same-vault batch (paths may be vault_id:rel; "
    "mixed vaults in one batch → bad_request). "
    "Each item: path + ops, or place-only ops without path (+ optional expected_mtime). "
    "Max 20 items; duplicate paths rejected. Partial failures continue; check per-item ok. "
    "XOR with path+ops — do not pass both. "
    "Cross-role parallel writes (e.g. two different notes) stay separate MCP calls."
)


class PatchNotesItem(BaseModel):
    """One path in a ``patch_notes`` batch."""

    model_config = ConfigDict(extra="forbid")

    path: str = ""
    ops: Annotated[list[PatchOp], Field(description=OPS_FIELD_DESC)]
    expected_mtime: float | None = Field(
        default=None,
        description=(
            "Optimistic concurrency for this path: pass mtime from a prior read/write. "
            "On stale_write, re-read and retry that item (or pass matching region hashes)."
        ),
    )
    expected_frontmatter_hash: str | None = Field(
        default=None,
        description=(
            "Allow FM-only ops when file mtime advanced but frontmatter bytes match."
        ),
    )
    expected_body_hash: str | None = Field(
        default=None,
        description=(
            "Allow body/section ops when file mtime advanced but body bytes match."
        ),
    )
    expected_content_hash: str | None = Field(
        default=None,
        description=(
            "Allow section/chunk ops when that span's hash still matches "
            "(from search/read_note chunk_hash content_hash)."
        ),
    )

    @model_validator(mode="after")
    def _place_or_path(self) -> PatchNotesItem:
        place_only = all(
            (hasattr(op, "op") and op.op == "place")
            or (isinstance(op, dict) and op.get("op") == "place")
            for op in self.ops
        )
        if place_only:
            return self
        if not (self.path or "").strip():
            raise ValueError("path required unless all ops are place")
        return self


def normalize_op_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize aliases for the markdown apply path (dict or model dump).

    - replace_text: top-level ``heading`` → ``scope.heading``;
      top-level ``chunk_hash`` → ``scope.chunk_hash`` (resolved later in ops)
    - replace_section / append / prepend: ``target`` → ``heading``
    Alias keys are stripped so apply_op sees one canonical shape.
    ``chunk_hash`` is kept until ``materialize_ops_chunk_hashes``.
    """
    data = dict(data)
    kind = data.get("op")

    if kind == "replace_text":
        top = data.pop("heading", None)
        top_ch = data.pop("chunk_hash", None)
        scope_raw = data.get("scope")
        scope: dict[str, Any] = dict(scope_raw) if isinstance(scope_raw, dict) else {}
        sh = scope.get("heading")
        if top is not None and sh is not None:
            _conflict(str(top), str(sh), left="heading", right="scope.heading")
        if top is not None:
            scope["heading"] = top
        sch = scope.get("chunk_hash")
        if top_ch is not None and sch is not None:
            _conflict(str(top_ch), str(sch), left="chunk_hash", right="scope.chunk_hash")
        if top_ch is not None:
            scope["chunk_hash"] = top_ch
        cleaned: dict[str, Any] = {}
        if scope.get("heading") is not None:
            cleaned["heading"] = scope["heading"]
        if scope.get("chunk_hash") is not None:
            cleaned["chunk_hash"] = scope["chunk_hash"]
        if cleaned:
            data["scope"] = cleaned
        else:
            data.pop("scope", None)
        data.pop("target", None)

    elif kind in ("replace_section", "append", "prepend"):
        target = data.pop("target", None)
        if target is not None:
            heading = data.get("heading")
            if heading is not None:
                _conflict(str(target), str(heading), left="target", right="heading")
            data["heading"] = target

    return data


def ops_to_dicts(ops: list[Any]) -> list[dict[str, Any]]:
    """Normalize MCP-validated models (or plain dicts) for ``apply_patch``."""
    out: list[dict[str, Any]] = []
    for op in ops:
        if isinstance(op, BaseModel):
            data = op.model_dump(mode="python", exclude_none=True)
        elif isinstance(op, dict):
            data = dict(op)
        else:
            raise TypeError(f"unsupported patch op type: {type(op)!r}")
        out.append(normalize_op_dict(data))
    return out
