"""MCP contract of compliance-kb: tool inputs and outputs (re-exported by `src.mcp_servers.compliance_kb`)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

RetrievalMode = Literal["hybrid_rrf_rerank", "hybrid_rrf", "bm25_only", "dense_only", "vector_only"]
SourceFilter = Literal["all", "regulatory", "internal"]

# Default mode (thresholds, BM25 parameters, weights and models: `config/models.yaml -> retrieval`).
DEFAULT_RETRIEVAL_MODE: RetrievalMode = "hybrid_rrf_rerank"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchRegulationsInput(_Strict):
    query: str = Field(description="Case-specific AML/KYC regulatory or SOP query")
    top_k: int = Field(default=5, ge=1, le=20)
    decompose: bool = Field(
        default=True,
        description="If True, decompose compound `;` / `and` queries into sub-queries and merge via RRF",
    )
    mode: RetrievalMode = DEFAULT_RETRIEVAL_MODE
    source_type: SourceFilter = "all"
    as_of_date: Optional[str] = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Optional ISO date (YYYY-MM-DD): exclude passages whose effective_date is later",
    )


class RegulationClause(_Strict):
    clause_id: str
    source: str
    title: str
    text: str
    relevance_score: float
    effective_date: str = ""
    category: str = ""
    source_type: str = "regulatory"
    source_url: str = ""
    retrieval_date: str = ""
    human_verified: bool = False


class SearchRegulationsOutput(_Strict):
    status: str = "ok"
    clauses: list[RegulationClause]
    query_used: str
    retrieval_method: str
    abstained: bool = False
    abstain_reason: str = ""


class GetClauseInput(_Strict):
    clause_id: str = Field(description="Exact passage identifier (e.g. PMLA-2002-S12-P01, FIU-IND-RFI-BA-01)")
