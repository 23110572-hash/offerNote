-- offerNote PostgreSQL schema, generated from database/models.py.
-- The API creates these tables automatically on startup.

CREATE TABLE users (
	id VARCHAR(36) NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	full_name VARCHAR(120) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	role VARCHAR(32) NOT NULL, 
	clearance VARCHAR(32) NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	failed_login_count INTEGER NOT NULL, 
	locked_until TIMESTAMP WITH TIME ZONE, 
	last_login_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_users PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE capital_exposures (
	id VARCHAR(36) NOT NULL, 
	category VARCHAR(40) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	limit_cr NUMERIC(38, 12) NOT NULL, 
	utilised_cr NUMERIC(38, 12) NOT NULL, 
	as_of VARCHAR(10) NOT NULL, 
	source VARCHAR(200) NOT NULL, 
	is_current BOOLEAN NOT NULL, 
	supersedes_id VARCHAR(36), 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_capital_exposures PRIMARY KEY (id), 
	CONSTRAINT fk_capital_exposures_supersedes_id_capital_exposures FOREIGN KEY(supersedes_id) REFERENCES capital_exposures (id), 
	CONSTRAINT fk_capital_exposures_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
);

CREATE TABLE ipo_workspaces (
	id VARCHAR(36) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	issuer_name VARCHAR(200) NOT NULL, 
	issue_type VARCHAR(32) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	details_source VARCHAR(10) DEFAULT 'auto' NOT NULL, 
	analysis_fingerprint VARCHAR(64), 
	analysed_at TIMESTAMP WITH TIME ZONE, 
	policy_id VARCHAR(36), 
	CONSTRAINT pk_ipo_workspaces PRIMARY KEY (id), 
	CONSTRAINT fk_ipo_workspaces_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
);

CREATE TABLE report_templates (
	id VARCHAR(36) NOT NULL, 
	kind VARCHAR(30) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	version INTEGER NOT NULL, 
	config JSON NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	created_by VARCHAR(36), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_report_templates PRIMARY KEY (id), 
	CONSTRAINT fk_report_templates_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
);

CREATE TABLE user_sessions (
	id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	token_hash VARCHAR(64) NOT NULL, 
	csrf_hash VARCHAR(64) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	revoked_at TIMESTAMP WITH TIME ZONE, 
	ip_address VARCHAR(64), 
	user_agent VARCHAR(255), 
	CONSTRAINT pk_user_sessions PRIMARY KEY (id), 
	CONSTRAINT fk_user_sessions_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX ix_user_sessions_token_hash ON user_sessions (token_hash);
CREATE INDEX ix_user_sessions_user_id ON user_sessions (user_id);

CREATE TABLE audit_events (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36), 
	actor_user_id VARCHAR(36), 
	actor_label VARCHAR(254) NOT NULL, 
	action VARCHAR(80) NOT NULL, 
	entity_type VARCHAR(50) NOT NULL, 
	entity_id VARCHAR(36), 
	before JSON, 
	after JSON, 
	reason TEXT, 
	ip_address VARCHAR(64), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_audit_events PRIMARY KEY (id), 
	CONSTRAINT fk_audit_events_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE SET NULL, 
	CONSTRAINT fk_audit_events_actor_user_id_users FOREIGN KEY(actor_user_id) REFERENCES users (id)
);
CREATE INDEX ix_audit_entity ON audit_events (entity_type, entity_id);
CREATE INDEX ix_audit_events_created_at ON audit_events (created_at);
CREATE INDEX ix_audit_events_workspace_id ON audit_events (workspace_id);

CREATE TABLE calculated_metrics (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	metric_key VARCHAR(60) NOT NULL, 
	label VARCHAR(200) NOT NULL, 
	category VARCHAR(40) NOT NULL, 
	period VARCHAR(20) NOT NULL, 
	value NUMERIC(38, 12), 
	unit VARCHAR(20) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	formula TEXT NOT NULL, 
	inputs JSON NOT NULL, 
	message TEXT, 
	computed_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_calculated_metrics PRIMARY KEY (id), 
	CONSTRAINT fk_calculated_metrics_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE
);
CREATE INDEX ix_calculated_metrics_workspace_id ON calculated_metrics (workspace_id);

CREATE TABLE compliance_reviews (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	rule_id VARCHAR(40) NOT NULL, 
	note TEXT NOT NULL, 
	reviewer_id VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_compliance_reviews PRIMARY KEY (id), 
	CONSTRAINT fk_compliance_reviews_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_compliance_reviews_reviewer_id_users FOREIGN KEY(reviewer_id) REFERENCES users (id)
);
CREATE INDEX ix_compliance_reviews_workspace_id ON compliance_reviews (workspace_id);

CREATE TABLE documents (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	doc_type VARCHAR(32) NOT NULL, 
	file_name VARCHAR(255) NOT NULL, 
	content_type VARCHAR(100) NOT NULL, 
	size_bytes BIGINT NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	version_label VARCHAR(100) NOT NULL, 
	document_date VARCHAR(10), 
	source_owner VARCHAR(200) NOT NULL, 
	confidentiality VARCHAR(32) NOT NULL, 
	snapshot_retrieved_at TIMESTAMP WITH TIME ZONE, 
	storage_key VARCHAR(500) NOT NULL, 
	page_count INTEGER, 
	status VARCHAR(32) NOT NULL, 
	uploaded_by VARCHAR(36) NOT NULL, 
	ingested_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_documents PRIMARY KEY (id), 
	CONSTRAINT uq_document_checksum UNIQUE (workspace_id, sha256), 
	CONSTRAINT fk_documents_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_documents_uploaded_by_users FOREIGN KEY(uploaded_by) REFERENCES users (id)
);
CREATE INDEX ix_documents_workspace_id ON documents (workspace_id);

CREATE TABLE exceptions (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	kind VARCHAR(40) NOT NULL, 
	severity VARCHAR(20) NOT NULL, 
	field_key VARCHAR(60), 
	period VARCHAR(20), 
	title VARCHAR(300) NOT NULL, 
	message TEXT NOT NULL, 
	details JSON, 
	status VARCHAR(20) NOT NULL, 
	resolution JSON, 
	resolved_by VARCHAR(36), 
	resolved_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_exceptions PRIMARY KEY (id), 
	CONSTRAINT uq_exception_fingerprint UNIQUE (workspace_id, fingerprint), 
	CONSTRAINT fk_exceptions_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_exceptions_resolved_by_users FOREIGN KEY(resolved_by) REFERENCES users (id)
);
CREATE INDEX ix_exceptions_workspace_id ON exceptions (workspace_id);

CREATE TABLE review_comments (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	entity_type VARCHAR(40) NOT NULL, 
	entity_id VARCHAR(80) NOT NULL, 
	body TEXT NOT NULL, 
	author_id VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_review_comments PRIMARY KEY (id), 
	CONSTRAINT fk_review_comments_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_review_comments_author_id_users FOREIGN KEY(author_id) REFERENCES users (id)
);
CREATE INDEX ix_review_comments_workspace_id ON review_comments (workspace_id);

CREATE TABLE document_pages (
	id VARCHAR(36) NOT NULL, 
	document_id VARCHAR(36) NOT NULL, 
	page_number INTEGER NOT NULL, 
	text_source VARCHAR(32) NOT NULL, 
	text TEXT NOT NULL, 
	char_count INTEGER NOT NULL, 
	table_count INTEGER NOT NULL, 
	tables JSON, 
	ocr_confidence DOUBLE PRECISION, 
	width DOUBLE PRECISION, 
	height DOUBLE PRECISION, 
	processed_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_document_pages PRIMARY KEY (id), 
	CONSTRAINT uq_document_page UNIQUE (document_id, page_number), 
	CONSTRAINT fk_document_pages_document_id_documents FOREIGN KEY(document_id) REFERENCES documents (id) ON DELETE CASCADE
);
CREATE INDEX ix_document_pages_document_id ON document_pages (document_id);

CREATE TABLE extracted_facts (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	field_key VARCHAR(60) NOT NULL, 
	period VARCHAR(20) NOT NULL, 
	basis VARCHAR(40) NOT NULL, 
	value_num NUMERIC(38, 12), 
	value_text TEXT, 
	value_json JSON, 
	unit VARCHAR(20) NOT NULL, 
	raw_value TEXT NOT NULL, 
	raw_unit VARCHAR(60), 
	document_id VARCHAR(36), 
	page_number INTEGER, 
	excerpt TEXT, 
	method VARCHAR(32) NOT NULL, 
	confidence DOUBLE PRECISION NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	version INTEGER NOT NULL, 
	supersedes_id VARCHAR(36), 
	is_current BOOLEAN NOT NULL, 
	selected BOOLEAN NOT NULL, 
	reason TEXT, 
	extraction_run VARCHAR(36), 
	created_by VARCHAR(36), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_extracted_facts PRIMARY KEY (id), 
	CONSTRAINT fk_extracted_facts_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_extracted_facts_document_id_documents FOREIGN KEY(document_id) REFERENCES documents (id) ON DELETE CASCADE, 
	CONSTRAINT fk_extracted_facts_supersedes_id_extracted_facts FOREIGN KEY(supersedes_id) REFERENCES extracted_facts (id), 
	CONSTRAINT fk_extracted_facts_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
);
CREATE INDEX ix_extracted_facts_workspace_id ON extracted_facts (workspace_id);
CREATE INDEX ix_fact_lookup ON extracted_facts (workspace_id, field_key, period);

CREATE TABLE investment_policies (
	id VARCHAR(36) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	version_label VARCHAR(100) NOT NULL, 
	effective_from VARCHAR(10), 
	status VARCHAR(20) NOT NULL, 
	rules JSON NOT NULL, 
	source_reference TEXT, 
	source_document_id VARCHAR(36), 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	verified_by VARCHAR(36), 
	verified_at TIMESTAMP WITH TIME ZONE, 
	CONSTRAINT pk_investment_policies PRIMARY KEY (id), 
	CONSTRAINT fk_investment_policies_source_document_id_documents FOREIGN KEY(source_document_id) REFERENCES documents (id) ON DELETE SET NULL, 
	CONSTRAINT fk_investment_policies_created_by_users FOREIGN KEY(created_by) REFERENCES users (id), 
	CONSTRAINT fk_investment_policies_verified_by_users FOREIGN KEY(verified_by) REFERENCES users (id)
);

CREATE TABLE processing_jobs (
	id VARCHAR(36) NOT NULL, 
	document_id VARCHAR(36) NOT NULL, 
	job_type VARCHAR(50) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	next_page INTEGER NOT NULL, 
	total_pages INTEGER NOT NULL, 
	attempts INTEGER NOT NULL, 
	last_error TEXT, 
	state JSON, 
	locked_until TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	completed_at TIMESTAMP WITH TIME ZONE, 
	CONSTRAINT pk_processing_jobs PRIMARY KEY (id), 
	CONSTRAINT fk_processing_jobs_document_id_documents FOREIGN KEY(document_id) REFERENCES documents (id) ON DELETE CASCADE
);
CREATE INDEX ix_processing_jobs_document_id ON processing_jobs (document_id);

CREATE TABLE compliance_tests (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	policy_id VARCHAR(36) NOT NULL, 
	rule_id VARCHAR(40) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	clause VARCHAR(200) NOT NULL, 
	threshold VARCHAR(200) NOT NULL, 
	actual VARCHAR(300) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	evidence JSON NOT NULL, 
	message TEXT, 
	utilisation JSON, 
	computed_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_compliance_tests PRIMARY KEY (id), 
	CONSTRAINT fk_compliance_tests_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_compliance_tests_policy_id_investment_policies FOREIGN KEY(policy_id) REFERENCES investment_policies (id)
);
CREATE INDEX ix_compliance_tests_workspace_id ON compliance_tests (workspace_id);

CREATE TABLE ic_notes (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	version INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	sections JSON NOT NULL, 
	recommendation JSON NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	policy_id VARCHAR(36), 
	template_id VARCHAR(36), 
	change_reason TEXT, 
	narrative_source VARCHAR(20) NOT NULL, 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	submitted_at TIMESTAMP WITH TIME ZONE, 
	approved_by VARCHAR(36), 
	approved_at TIMESTAMP WITH TIME ZONE, 
	approval_note TEXT, 
	CONSTRAINT pk_ic_notes PRIMARY KEY (id), 
	CONSTRAINT uq_ic_note_version UNIQUE (workspace_id, version), 
	CONSTRAINT fk_ic_notes_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_ic_notes_policy_id_investment_policies FOREIGN KEY(policy_id) REFERENCES investment_policies (id), 
	CONSTRAINT fk_ic_notes_template_id_report_templates FOREIGN KEY(template_id) REFERENCES report_templates (id), 
	CONSTRAINT fk_ic_notes_created_by_users FOREIGN KEY(created_by) REFERENCES users (id), 
	CONSTRAINT fk_ic_notes_approved_by_users FOREIGN KEY(approved_by) REFERENCES users (id)
);
CREATE INDEX ix_ic_notes_workspace_id ON ic_notes (workspace_id);

CREATE TABLE generated_reports (
	id VARCHAR(36) NOT NULL, 
	workspace_id VARCHAR(36) NOT NULL, 
	kind VARCHAR(30) NOT NULL, 
	version INTEGER NOT NULL, 
	ic_note_id VARCHAR(36), 
	file_name VARCHAR(255) NOT NULL, 
	content_type VARCHAR(120) NOT NULL, 
	storage_key VARCHAR(500) NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	confidentiality VARCHAR(32) NOT NULL, 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_generated_reports PRIMARY KEY (id), 
	CONSTRAINT fk_generated_reports_workspace_id_ipo_workspaces FOREIGN KEY(workspace_id) REFERENCES ipo_workspaces (id) ON DELETE CASCADE, 
	CONSTRAINT fk_generated_reports_ic_note_id_ic_notes FOREIGN KEY(ic_note_id) REFERENCES ic_notes (id), 
	CONSTRAINT fk_generated_reports_created_by_users FOREIGN KEY(created_by) REFERENCES users (id)
);
CREATE INDEX ix_generated_reports_workspace_id ON generated_reports (workspace_id);

ALTER TABLE ipo_workspaces ADD CONSTRAINT fk_ipo_workspaces_policy_id FOREIGN KEY(policy_id) REFERENCES investment_policies (id);
