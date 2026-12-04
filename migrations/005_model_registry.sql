-- Catálogo de benchmarks de modelos para scout de roteamento dinâmico.
-- Schema RESERVADO: o ModelScout atual usa catálogo in-memory (seed);
-- nenhum writer/reader de aplicação grava nesta tabela ainda.
-- Aplicar só quando houver camada de repositório + HITL para popular benchmarks.

CREATE SCHEMA IF NOT EXISTS yby_research;

CREATE TABLE IF NOT EXISTS yby_research.model_benchmarks (
    id SERIAL PRIMARY KEY,
    model_tag TEXT NOT NULL,
    provider VARCHAR(32) NOT NULL,
    role VARCHAR(32) NOT NULL,
    params_b DOUBLE PRECISION NOT NULL,
    active_params_b DOUBLE PRECISION,
    estimated_vram_mb INTEGER NOT NULL,
    estimated_ram_mb INTEGER NOT NULL,
    benchmark_score DOUBLE PRECISION NOT NULL DEFAULT 0,
    source_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_installed BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (model_tag, provider, role)
);

CREATE INDEX IF NOT EXISTS idx_yby_research_model_benchmarks_role_score
    ON yby_research.model_benchmarks (role, provider, benchmark_score DESC);
