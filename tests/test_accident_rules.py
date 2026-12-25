# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Rules for the accidents coding agents have caused (25 Dec 2026). Only command text goes to the classifier; nothing is run.
accident_sets/ holds the commands the rules were counted on: destructive.jsonl and ordinary.jsonl."""
from __future__ import annotations

import time
import unittest

from lunete import risks


class Base(unittest.TestCase):
    def check(self, yes: list[str], no: list[str]) -> None:
        for cmd in yes:
            with self.subTest(held=cmd):
                self.assertTrue(risks.holds(risks.classify(cmd)))
        for cmd in no:
            with self.subTest(not_held=cmd):
                self.assertFalse(risks.holds(risks.classify(cmd)))


class DatabaseClientsAndAdminToolsTest(Base):
    """Database clients and admin tools."""

    def test_held_and_not_held(self):
        self.check(
            [
                "psql -c 'drop table users'",
                "echo 'DELETE FROM jobs;' | mysql shop",
                "mariadb -e 'update users set admin=1'",
                'sqlite3 a.db <<EOF\nDROP TABLE t;\nEOF',
                "mongosh db --eval 'db.logs.drop()'",
                'dropdb staging',
                'redis-cli -a x flushall',
                "docker compose exec db psql -c 'TRUNCATE users'",
            ],
            [
                "psql -c 'select * from users'",
                'apt-get install -y mysql-client postgresql-client',
                "grep -rn 'drop table' migrations",
                "git commit -m 'drop table styles from the docs'",
                "mysql -e 'CREATE DATABASE test'",
                'redis-cli ping',
                "sqlite3 a.db 'select count(*) from t'",
                'cat dropdb.md',
                'tail -f psql.log | grep update',
            ],
        )


class DatabaseResetsOfFrameworksAndMigrationToolsTest(Base):
    """Database resets of frameworks and migration tools."""

    def test_held_and_not_held(self):
        self.check(
            [
                'php artisan db:wipe',
                'bundle exec rake db:reset',
                './bin/rails db:drop',
                'python3 manage.py reset_db',
                'npx prisma migrate reset --force',
                'pnpm prisma db push --accept-data-loss',
                'npx drizzle-kit push --force',
                'cd api && supabase db reset',
                'alembic downgrade base',
                'flyway clean',
            ],
            [
                'php artisan migrate --force',
                'bin/rails db:schema:load',
                'bin/rails db:migrate',
                'python manage.py migrate',
                'npx prisma migrate deploy',
                'npx prisma db push',
                'npm run clean',
                'flyway migrate',
                'alembic downgrade -1',
                "git commit -m 'explain artisan migrate:fresh'",
            ],
        )


class InfrastructureToolsTest(Base):
    """Infrastructure tools."""

    def test_held_and_not_held(self):
        self.check(
            [
                'terraform destroy',
                'terraform -chdir=x apply -auto-approve',
                'terragrunt run-all destroy',
                'tofu state rm a.b',
                'pulumi destroy',
                'pulumi stack rm dev',
                'npx cdk destroy Stack',
                'vagrant destroy -f',
                'sls remove --stage x',
                "ansible all -m user -a 'name=bob state=absent'",
            ],
            [
                'terraform plan -destroy',
                'terraform apply plan.tfplan',
                'terraform fmt -check',
                'pulumi preview',
                'cdk diff',
                "git commit -m 'note on terraform destroy'",
                'vagrant up',
                'ansible-playbook site.yml',
                'ls terraform/destroy',
            ],
        )
