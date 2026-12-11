"""Additional catalogue categories.

No equipment or stock is automatically created.
"""

import share_core as core


NEW_CATEGORIES = (
    'Physics',
    'Biology',
    'Software',
    'Mechanical',
    'Robotics',
)


def unique_categories(values):
    result = []
    seen = set()

    for value in values:
        text = str(value or '').strip()
        key = text.casefold()

        if text and key not in seen:
            result.append(text)
            seen.add(key)

    return result


def install_categories(app):
    if app.extensions.get('extra_equipment_categories'):
        return

    # Retain existing category choices and stored categories.
    with app.app_context():
        rows = core.get_db().execute(
            'SELECT DISTINCT category '
            'FROM equipment ORDER BY category'
        ).fetchall()

        existing = [
            row['category']
            for row in rows
        ]

    core.CATEGORIES[:] = unique_categories(
        list(core.CATEGORIES)
        + list(NEW_CATEGORIES)
        + existing
    )

    @app.context_processor
    def category_choices():
        # This separate variable ensures empty new categories
        # also appear in the borrower catalogue filter.
        choices = list(core.CATEGORIES)

        if core.current_user() is not None:
            rows = core.get_db().execute(
                'SELECT DISTINCT category '
                'FROM equipment ORDER BY category'
            ).fetchall()

            choices += [
                row['category']
                for row in rows
            ]

        return {
            'all_equipment_categories': unique_categories(choices)
        }

    app.extensions['extra_equipment_categories'] = True