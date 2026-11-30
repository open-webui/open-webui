"""merge custom token_jti branch into the 0.13.5 chain

Revision ID: b2d4f6a8c0e1
Revises: 5e7a2c9d4b13, f1a2b3c4d5e6

커스텀 리비전 f1a2b3c4d5e6(auth.token_jti)은 0.10.2 head 였던 42e2978c7933 의 자식이고,
업스트림 0.11~0.13 체인도 같은 42e2978c7933 에서 이어진다. 즉 두 갈래가 생긴다.

0.10.2-fix1 계열 운영 DB 는 alembic_version 이 f1a2b3c4d5e6 으로 stamp 돼 있으므로,
f1a2b3c4d5e6 의 down_revision 을 새 업스트림 head 로 옮기면 alembic 이 "이미 최신"으로
판단해 0.11~0.13 마이그레이션 전부를 건너뛴다(스키마 누락으로 기동 실패).

그래서 f1a2b3c4d5e6 은 건드리지 않고, 이 merge 리비전으로 두 갈래를 합쳐 head 를 하나로
유지한다. f1a2b3c4d5e6 에 stamp 된 DB 는 upgrade 시 업스트림 갈래(856c5b02fb54 →
5e7a2c9d4b13)가 순서대로 적용된 뒤 이 리비전에 도달한다. 스키마 변경은 없다.

차기 업스트림 버전으로 올릴 때도 같은 방식으로 한다: 기존 리비전의 down_revision 을
바꾸지 말고, (이 리비전, 새 업스트림 head) 를 부모로 하는 merge 리비전을 새로 추가할 것.
"""

revision = 'b2d4f6a8c0e1'
down_revision = ('5e7a2c9d4b13', 'f1a2b3c4d5e6')
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
