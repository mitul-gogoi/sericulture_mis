"""Split raw silk into machine and hand variants; drop the two silk-waste products.

Each of the three reeling/spinning activities produced one generic "Raw Silk". Machine and
hand output are genuinely different products with different yields, so each becomes two:

    Eri Spinning      Eri Raw Silk       -> Eri Machine-Spun Raw Silk   + Eri Hand-Spun Raw Silk
    Muga Reeling      Muga Raw Silk      -> Muga Machine-Reeled ...     + Muga Hand-Reeled ...
    Mulberry Reeling  Mulberry Raw Silk  -> Mulberry Machine-Reeled ... + Mulberry Hand-Reeled ...

RENAME, THEN ADD -- not deactivate-and-recreate. The existing product is renamed to the
machine variant, so its STAP rows and both of its conversion standards follow automatically
by product_id and nothing has to be rebuilt. Only the hand variant is new.

THE CHAIN MUST NOT BREAK. Each of these is both an OUTPUT of its activity and the INPUT to
the matching weaving activity, so weaving gains BOTH variants as inputs. This is not
cosmetic: stap_options() marks an input `is_chain_internal` when some activity in the silk
type produces it, which is what enables the "Own Source" stock draw-down. Leaving weaving
pointed at a product nothing produces would silently zero that.

Conversion standards go 20 -> 24: the six naming a raw silk are split one per variant,
initially carrying the same percentages (a starting point for the State Admin to refine --
hand and machine yields really do differ), and the two silk-waste standards are deleted.

Muga Silk Waste and Mulberry Silk Waste are removed entirely at the Directorate's request.
Verified safe before writing this: one STAP row and one conversion standard each, zero
yields, zero stock, and no farmer holds either STAP id.

Idempotent: every step matches on the current name and skips if the work is already done,
so re-running changes nothing.
"""
import uuid

import sqlalchemy as sa
from alembic import op

revision = "e0f1a2b3c4d5"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None

# (generic name, machine variant, hand variant, producing activity, weaving activity)
SPLITS = [
    ("Eri Raw Silk", "Eri Machine-Spun Raw Silk", "Eri Hand-Spun Raw Silk",
     "Eri Spinning", "Eri Weaving"),
    ("Muga Raw Silk", "Muga Machine-Reeled Raw Silk", "Muga Hand-Reeled Raw Silk",
     "Muga Reeling", "Muga Weaving"),
    ("Mulberry Raw Silk", "Mulberry Machine-Reeled Raw Silk", "Mulberry Hand-Reeled Raw Silk",
     "Mulberry Reeling", "Mulberry Weaving"),
]

WASTE = ["Muga Silk Waste", "Mulberry Silk Waste"]


def _scalar(bind, sql, **kw):
    return bind.execute(sa.text(sql), kw).scalar()


def upgrade() -> None:
    bind = op.get_bind()

    for generic, machine, hand, producer, weaver in SPLITS:
        # ---- 1. rename the generic product to the machine variant ----------
        pid = _scalar(bind, "SELECT id FROM products WHERE product_name = :n", n=generic)
        if pid:
            bind.execute(sa.text("UPDATE products SET product_name = :new WHERE id = :id"),
                         {"new": machine, "id": pid})
        else:
            pid = _scalar(bind, "SELECT id FROM products WHERE product_name = :n", n=machine)
        if not pid:
            continue  # neither name present: nothing seeded for this silk type

        uom = _scalar(bind, "SELECT unit_of_measure FROM products WHERE id = :id", id=pid) or "kg"
        silk_type_id = _scalar(
            bind, "SELECT silk_type_id FROM products WHERE id = :id", id=pid)

        # ---- 2. create the hand variant ------------------------------------
        hid = _scalar(bind, "SELECT id FROM products WHERE product_name = :n", n=hand)
        if not hid:
            hid = str(uuid.uuid4())
            bind.execute(sa.text("""
                INSERT INTO products (id, product_name, unit_of_measure, silk_type_id,
                                      is_byproduct, is_perishable, show_in_dashboard,
                                      default_source_category_id, is_active, created_at)
                SELECT :id, :name, :uom, :stid, is_byproduct, is_perishable,
                       show_in_dashboard, default_source_category_id, true, now()
                FROM products WHERE id = :src
            """), {"id": hid, "name": hand, "uom": uom, "stid": silk_type_id, "src": pid})

        # ---- 3. STAP: hand variant as producer OUTPUT and weaver INPUT ------
        for activity_name, role in ((producer, "OUTPUT"), (weaver, "INPUT")):
            act_id = _scalar(bind, "SELECT id FROM activities WHERE activity_name = :n",
                             n=activity_name)
            if not act_id:
                continue
            exists = _scalar(bind, """
                SELECT id FROM silk_type_activity_products
                WHERE activity_id = :a AND product_id = :p AND role = :r
            """, a=act_id, p=hid, r=role)
            if exists:
                continue
            # Copy silk_type_id/input_group off the machine row so the new row is
            # configured identically -- notably input_source_category_id, which drives
            # which source types the officer may pick for a weaving input.
            bind.execute(sa.text("""
                INSERT INTO silk_type_activity_products
                    (id, silk_type_id, activity_id, product_id, role, input_group,
                     input_source_category_id, is_active, created_at)
                SELECT :id, silk_type_id, activity_id, :hid, role, input_group,
                       input_source_category_id, true, now()
                FROM silk_type_activity_products
                WHERE activity_id = :a AND product_id = :mid AND role = :r
                LIMIT 1
            """), {"id": str(uuid.uuid4()), "hid": hid, "a": act_id, "mid": pid, "r": role})

        # ---- 4. duplicate each conversion standard for the hand variant -----
        for col, other in (("output_product_id", "input_product_id"),
                           ("input_product_id", "output_product_id")):
            rows = bind.execute(sa.text(f"""
                SELECT id, silk_type_id, {other} AS other_id, standard_input_qty,
                       output_min_qty, output_max_qty, min_pct, max_pct
                FROM conversion_standards WHERE {col} = :pid AND is_active
            """), {"pid": pid}).fetchall()
            for r in rows:
                dup = _scalar(bind, f"""
                    SELECT id FROM conversion_standards
                    WHERE {col} = :hid AND {other} = :oid
                """, hid=hid, oid=r.other_id)
                if dup:
                    continue
                bind.execute(sa.text(f"""
                    INSERT INTO conversion_standards
                        (id, silk_type_id, {col}, {other}, standard_input_qty,
                         output_min_qty, output_max_qty, min_pct, max_pct, is_active,
                         created_at)
                    VALUES (:id, :stid, :hid, :oid, :sq, :omin, :omax, :mn, :mx, true, now())
                """), {"id": str(uuid.uuid4()), "stid": r.silk_type_id, "hid": hid,
                       "oid": r.other_id, "sq": r.standard_input_qty,
                       "omin": r.output_min_qty, "omax": r.output_max_qty,
                       "mn": r.min_pct, "mx": r.max_pct})

    # ---- 5. delete the two silk-waste products, references first ------------
    for name in WASTE:
        wid = _scalar(bind, "SELECT id FROM products WHERE product_name = :n", n=name)
        if not wid:
            continue
        bind.execute(sa.text("DELETE FROM conversion_standards "
                             "WHERE input_product_id = :id OR output_product_id = :id"), {"id": wid})
        bind.execute(sa.text("DELETE FROM silk_type_activity_products WHERE product_id = :id"),
                     {"id": wid})
        bind.execute(sa.text("DELETE FROM products WHERE id = :id"), {"id": wid})


def downgrade() -> None:
    """Fold the hand variant back in and restore the generic name.

    The silk-waste products are NOT restored -- they were deleted at the Directorate's
    request and reviving them would put back master data nobody wants. Any production
    recorded against a hand variant is deleted with it, which is why this is only safe
    while those products are unused.
    """
    bind = op.get_bind()
    for generic, machine, hand, _producer, _weaver in SPLITS:
        hid = _scalar(bind, "SELECT id FROM products WHERE product_name = :n", n=hand)
        if hid:
            bind.execute(sa.text("DELETE FROM conversion_standards "
                                 "WHERE input_product_id = :id OR output_product_id = :id"), {"id": hid})
            bind.execute(sa.text("DELETE FROM silk_type_activity_products WHERE product_id = :id"),
                         {"id": hid})
            bind.execute(sa.text("DELETE FROM products WHERE id = :id"), {"id": hid})
        bind.execute(sa.text("UPDATE products SET product_name = :old WHERE product_name = :new"),
                     {"old": generic, "new": machine})
