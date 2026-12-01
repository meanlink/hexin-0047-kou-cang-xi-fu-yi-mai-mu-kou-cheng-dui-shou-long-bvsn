def seed(conn):
    conn.execute(
        """INSERT INTO trim_boxes (code,sale_table) VALUES ('BOX-TRIM9','Opera Friends Sale Table')
           ON CONFLICT (code) DO NOTHING""",
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO wooden_buttons (code,box_code,color_tag,side,shade,contour,gap_mm,width_mm)
               VALUES (%s,'BOX-TRIM9',%s,%s,%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING""",
            [
                ("MA-01", "TAG-M01", "main", "maple", "round", 3.9, 24.2),
                ("AC-01", "TAG-A01", "accent", "maple", "round", 4.0, 24.3),
                ("AC-02", "TAG-A02", "accent", "maple", "round", 4.1, 24.1),
                ("MA-02", "TAG-M02", "main", "walnut", "oval", 5.0, 28.0),
                ("AC-03", "TAG-A03", "accent", "walnut", "oval", 5.2, 28.1),
                ("MA-03", "TAG-M03", "main", "ebony", "round", 5.4, 30.2),
                ("AC-04", "TAG-A04", "accent", "ebony", "round", 5.1, 30.2),
                ("MA-04", "TAG-M04", "main", "maple", "oval", 8.1, 33.2),
            ],
        )
