from app import app, db, User
from sqlalchemy import inspect

with app.app_context():
    inspector = inspect(db.engine)
    tables = inspector.get_table_names()
    print('Database tables:', tables)
    print('User count:', User.query.count())
    if User.query.count() == 0:
        print('Creating demo user...')
        demo_user = User(name='Demo User', email='demo@example.com')
        demo_user.set_password('demo123')
        db.session.add(demo_user)
        db.session.commit()
        print('Demo user created!')
    else:
        user = User.query.first()
        print(f'First user: {user.name} ({user.email})')