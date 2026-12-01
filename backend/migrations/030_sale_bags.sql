CREATE TABLE sale_bags (
    code text PRIMARY KEY,
    candidate_id bigint NOT NULL REFERENCES pair_candidates(id),
    packed_by text NOT NULL REFERENCES users(username),
    sealed_by text REFERENCES users(username)
);
CREATE TABLE bag_buttons (
    button_code text PRIMARY KEY REFERENCES wooden_buttons(code),
    bag_code text NOT NULL REFERENCES sale_bags(code),
    side text NOT NULL CHECK (side IN ('main','accent')),
    confirmed_color_tag text NOT NULL REFERENCES wooden_buttons(color_tag),
    UNIQUE (bag_code,side)
);
