-- 义卖前补测：更正测量登记与整盒重算
CREATE TABLE remeasurements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    box_code text NOT NULL REFERENCES trim_boxes(code),
    button_code text NOT NULL,
    gap_mm numeric(5,2) NOT NULL CHECK (gap_mm BETWEEN 2 AND 12),
    width_mm numeric(5,2) NOT NULL CHECK (width_mm BETWEEN 10 AND 45),
    received_by text NOT NULL REFERENCES users(username),
    received_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (box_code, button_code) REFERENCES wooden_buttons(box_code, code)
);
CREATE INDEX remeasurements_box_idx ON remeasurements(box_code, id);

-- 每个盒子至多一条重算状态行，pending 期间冻结该盒装袋与盖章
CREATE TABLE recalculations (
    box_code text PRIMARY KEY REFERENCES trim_boxes(code),
    status text NOT NULL CHECK (status IN ('pending', 'succeeded', 'failed')),
    job_id bigint REFERENCES jobs(id),
    queued_by text REFERENCES users(username),
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- 配对单版本化：同一盒子行就地升版，历史候选以 active=false 留档
ALTER TABLE pair_sheets ADD COLUMN version integer NOT NULL DEFAULT 1;
ALTER TABLE pair_sheets ADD COLUMN recalculated_at timestamptz;

ALTER TABLE pair_candidates ADD COLUMN version integer NOT NULL DEFAULT 1;
ALTER TABLE pair_candidates ADD COLUMN active boolean NOT NULL DEFAULT true;
ALTER TABLE pair_candidates DROP CONSTRAINT pair_candidates_box_code_main_code_accent_code_key;
CREATE UNIQUE INDEX pair_candidates_active_uk
    ON pair_candidates(box_code, main_code, accent_code) WHERE active;

-- 义卖袋生命周期：active 正常（含已盖章）/ retained 重算后留袋 / unpacked 拆袋还库
ALTER TABLE sale_bags ADD COLUMN status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active', 'retained', 'unpacked'));
ALTER TABLE sale_bags ADD COLUMN sheet_version integer;
ALTER TABLE sale_bags ADD COLUMN decided_at timestamptz;
ALTER TABLE sale_bags ADD COLUMN decided_by text REFERENCES users(username);
ALTER TABLE sale_bags ADD COLUMN decision_reason text;
-- 装袋时冻结的原推荐依据快照，候选换版后仍随包留档
ALTER TABLE sale_bags ADD COLUMN basis_candidate jsonb;
