"""Review-screen quantity tests — drives the real screen with Streamlit's
AppTest. Network-free.

Run with:  python3 -m screens._review_tests
"""

from streamlit.testing.v1 import AppTest

# Zucchini, 2026-10-11: matched "Zucchini Tray, 3 ct" (2 -> 1 tray), swapped
# to loose zucchini, and the tray's 1 went to the cart.
_APP = '''
import streamlit as st
from screens import review
if "matched_items" not in st.session_state:
    tray = {"upc": "1", "product_name": "Zucchini Tray", "size": "3 ct",
            "brand": "", "price": 3.0, "in_stock": True, "sold_by": "UNIT"}
    loose = {"upc": "2", "product_name": "Zucchini", "size": "1 lb",
             "brand": "", "price": 1.5, "in_stock": True, "sold_by": "WEIGHT"}
    st.session_state.matched_items = [{
        "item_key": "zucchini", "item_name": "Zucchini", "quantity": 1.0,
        "requested_quantity": 2, "unit": "count", "notes": "",
        "match_type": "Best Match", "primary": tray, "alternatives": [loose, tray]}]
    st.session_state.review_index = 0
    st.session_state.confirmed_items = []
    st.session_state.skipped_items = []
    st.session_state.scan_result = {}
review.render()
'''


def main() -> None:
    at = AppTest.from_string(_APP, default_timeout=30).run()
    assert not at.exception, at.exception
    qty = lambda: at.number_input(key="qty_input_0").value
    assert qty() == 1.0, qty()
    print("✓ 2 zucchini against a 3 ct tray proposes 1 tray")

    at.button(key="swap_0_0").click().run()
    assert not at.exception, at.exception
    assert qty() == 2.0, qty()
    assert not at.session_state["qty_user_edited_0"]
    print("✓ swapping to loose zucchini proposes 2, not the tray's 1")

    at.number_input(key="qty_input_0").set_value(3.0).run()
    assert at.session_state["qty_0"] == 3.0 and at.session_state["qty_user_edited_0"]
    at.run()
    assert qty() == 3.0
    print("✓ a typed quantity survives reruns")

    at.button(key="swap_0_1").click().run()  # back to the tray
    assert qty() == 1.0, qty()
    print("✓ a swap recomputes even after an edit (3 loose != 3 trays)")
    assert not at.warning, [w.value for w in at.warning]
    print("\n✓ All tests passed.")


if __name__ == "__main__":
    main()
