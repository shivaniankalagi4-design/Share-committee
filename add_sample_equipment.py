"""Add demonstration equipment to the five new categories.

Run with the Flask server stopped:
    python add_sample_equipment.py

Existing equipment and transactions are not replaced.
"""

import sqlite3
from datetime import datetime
from pathlib import Path


PROJECT = Path(__file__).resolve().parent
DB_FILE = PROJECT / 'instruments.db'

# Demonstration values only.
# These are not verified physical inventory or actual prices.
DEMO_QUANTITY = 3
DEMO_RENT_PER_DAY = 0.0
DEMO_VALUE = 0.0


SAMPLES = (
    (
        'Physics',
        'Simple Pendulum Kit',
        'Stand, string and bob for introductory oscillation experiments.'
    ),
    (
        'Physics',
        'Magnetism Demonstration Kit',
        'Magnets and demonstration materials for magnetic field activities.'
    ),
    (
        'Physics',
        'Optics Experiment Kit',
        'Lenses, mirrors and a holder set for basic optics demonstrations.'
    ),

    (
        'Biology',
        'Compound Microscope',
        'Microscope for examining prepared educational specimens.'
    ),
    (
        'Biology',
        'Prepared Slide Kit',
        'Reusable prepared teaching slides for introductory microscopy.'
    ),
    (
        'Biology',
        'Micropipette Training Kit',
        'Reusable training equipment for supervised liquid-handling practice.'
    ),

    (
        'Software',
        'Python Programming Practice Kit',
        'Reusable course kit for Python exercises; '
        'no accounts or licence keys are supplied.'
    ),
    (
        'Software',
        'Web Development Training Kit',
        'Reusable learning materials for HTML, CSS and JavaScript practice; '
        'no digital access service is included.'
    ),
    (
        'Software',
        'Software Testing Practice Kit',
        'Reusable learning materials for test-case design; '
        'no software licence activation is included.'
    ),

    (
        'Mechanical',
        'Gear Demonstration Kit',
        'Gear set for demonstrating motion and transmission principles.'
    ),
    (
        'Mechanical',
        'Hand Tool Set',
        'Reusable hand tools for supervised mechanical workshop practice.'
    ),
    (
        'Mechanical',
        'Mechanical Measurement Kit',
        'Reusable measuring-tool kit for dimensional measurement practice.'
    ),

    (
        'Robotics',
        'Robot Arm Training Kit',
        'Educational robot arm kit for supervised assembly and control practice.'
    ),
    (
        'Robotics',
        'Line Following Robot Kit',
        'Educational mobile robot kit for line-following demonstrations.'
    ),
    (
        'Robotics',
        'Robotics Sensor Kit',
        'Reusable sensor modules and accessories for robotics experiments.'
    ),
)


def main():
    if not DB_FILE.is_file():
        raise SystemExit(
            'STOP: instruments.db was not found beside this script. '
            'Place this file beside app.py and your existing database. '
            'No new database has been created.'
        )

    db = sqlite3.connect(DB_FILE, timeout=30)
    db.row_factory = sqlite3.Row

    try:
        db.execute('PRAGMA foreign_keys = ON')

        columns = {
            row['name']
            for row in db.execute('PRAGMA table_info(equipment)')
        }

        required = {
            'name',
            'category',
            'description',
            'location',
            'total_qty',
            'available_qty',
            'low_stock_threshold',
            'estimated_value',
            'rent_per_day',
        }

        missing = required - columns

        if missing:
            raise SystemExit(
                'STOP: Your equipment table is missing: '
                + ', '.join(sorted(missing))
                + '. No equipment was added.'
            )

        # Make a database backup before inserting anything.
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')

        backup = PROJECT / (
            f'instruments_before_demo_catalogue_{stamp}.db'
        )

        with sqlite3.connect(backup) as backup_db:
            db.backup(backup_db)

        added = []
        skipped = []

        print('Database:', DB_FILE)
        print('Backup  :', backup)
        print()

        # All inserts succeed together, or they are rolled back.
        with db:
            db.execute('BEGIN IMMEDIATE')

            existing_names = {
                str(row['name']).strip().casefold()
                for row in db.execute(
                    'SELECT name FROM equipment'
                )
            }

            for category, name, description in SAMPLES:
                key = name.strip().casefold()

                # Never overwrite an existing item.
                if key in existing_names:
                    skipped.append(name)
                    continue

                db.execute(
                    'INSERT INTO equipment '
                    '(name, category, description, location, '
                    'total_qty, available_qty, low_stock_threshold, '
                    'estimated_value, rent_per_day) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (
                        name,
                        category,
                        'DEMO SAMPLE - not verified physical inventory. '
                        + description,
                        f'Demo {category} Collection',
                        DEMO_QUANTITY,
                        DEMO_QUANTITY,
                        1,
                        DEMO_VALUE,
                        DEMO_RENT_PER_DAY,
                    )
                )

                existing_names.add(key)
                added.append((category, name))

        for category, name in added:
            print(f'ADDED: {category} - {name}')

        for name in skipped:
            print(f'SKIPPED existing name: {name}')

        print()
        print(
            f'Completed: {len(added)} added; '
            f'{len(skipped)} existing names skipped.'
        )

        print(
            'Existing equipment, stock, borrowers '
            'and transactions were not updated.'
        )

        print(
            'New DEMO items: 3 units each; '
            'daily rent Rs.0; estimated value Rs.0.'
        )

        print(
            'These values are placeholders, '
            'NOT confirmed inventory or pricing.'
        )

        print(
            'Use Admin > Edit to enter real details '
            'before offering actual equipment.'
        )

        print(
            'No software activation, downloads or '
            'licence-sharing permissions are provided.'
        )

        print(
            'Next: python app.py, then open '
            '/equipment in the browser.'
        )

    finally:
        db.close()


if __name__ == '__main__':
    main()