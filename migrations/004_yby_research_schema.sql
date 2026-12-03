-- YBY Research schema: fontes confiáveis, debates do conselho e evolução.
-- Idempotente; dimensão 768 alinhada a nomic-embed-text (CPU).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS yby_research;

CREATE TABLE IF NOT EXISTS yby_research.sources (
    id SERIAL PRIMARY KEY,
    url TEXT UNIQUE NOT NULL,
    domain TEXT NOT NULL,
    trust_tier SMALLINT NOT NULL DEFAULT 2,
    title TEXT,
    content_md TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    embedding vector(768),
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS yby_research.council_debates (
    id SERIAL PRIMARY KEY,
    topic TEXT NOT NULL,
    problem_summary TEXT NOT NULL,
    models_used JSONB NOT NULL,
    transcript JSONB NOT NULL,
    consensus_spec TEXT NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS yby_research.debate_sources (
    debate_id INTEGER NOT NULL REFERENCES yby_research.council_debates (id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES yby_research.sources (id) ON DELETE CASCADE,
    citation_tag VARCHAR(10),
    PRIMARY KEY (debate_id, source_id)
);

CREATE TABLE IF NOT EXISTS yby_research.evolution_log (
    id SERIAL PRIMARY KEY,
    debate_id INTEGER REFERENCES yby_research.council_debates (id) ON DELETE SET NULL,
    repo_name TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    pr_url TEXT,
    pytest_passed BOOLEAN NOT NULL DEFAULT FALSE,
    tests_count INTEGER,
    outcome_notes TEXT,
    embedding vector(768),
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_yby_research_sources_embedding_hnsw
    ON yby_research.sources
    USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS idx_yby_research_evolution_log_embedding_hnsw
    ON yby_research.evolution_log
    USING hnsw (embedding vector_cosine_ops);
