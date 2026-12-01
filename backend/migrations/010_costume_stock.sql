CREATE TABLE trim_boxes (
    code text PRIMARY KEY,
    sale_table text NOT NULL
);
CREATE TABLE wooden_buttons (
    code text PRIMARY KEY,
    box_code text NOT NULL REFERENCES trim_boxes(code),
    color_tag text NOT NULL UNIQUE,
    side text NOT NULL CHECK (side IN ('main','accent')),
    shade text NOT NULL CHECK (shade IN ('maple','walnut','ebony')),
    contour text NOT NULL CHECK (contour IN ('round','oval')),
    gap_mm numeric(5,2) NOT NULL CHECK (gap_mm BETWEEN 2 AND 12),
    width_mm numeric(5,2) NOT NULL CHECK (width_mm BETWEEN 10 AND 45),
    UNIQUE (box_code,code)
);
