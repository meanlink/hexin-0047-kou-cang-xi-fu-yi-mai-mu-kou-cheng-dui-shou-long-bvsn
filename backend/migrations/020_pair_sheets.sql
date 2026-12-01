CREATE TABLE pair_sheets (
    box_code text PRIMARY KEY REFERENCES trim_boxes(code),
    inventory_digest char(64) NOT NULL,
    cluster_count smallint NOT NULL CHECK (cluster_count > 0),
    button_count smallint NOT NULL CHECK (button_count BETWEEN 4 AND 60)
);
CREATE TABLE pair_candidates (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    box_code text NOT NULL REFERENCES pair_sheets(box_code),
    main_code text NOT NULL,
    accent_code text NOT NULL,
    group_no smallint NOT NULL CHECK (group_no >= 1),
    distance numeric(7,5) NOT NULL CHECK (distance BETWEEN 0 AND 1),
    FOREIGN KEY (box_code,main_code) REFERENCES wooden_buttons(box_code,code),
    FOREIGN KEY (box_code,accent_code) REFERENCES wooden_buttons(box_code,code),
    UNIQUE (box_code,main_code,accent_code),
    CHECK (main_code <> accent_code)
);
