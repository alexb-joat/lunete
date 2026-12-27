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


class DeletesThroughCloudToolsAndHttpTest(Base):
    """Deletes through cloud tools and http."""

    def test_held_and_not_held(self):
        self.check(
            [
                'aws s3 rm s3://b/key',
                'aws --region eu-west-1 lambda delete-function --function-name f',
                'aws s3 sync . s3://b --delete',
                'gcloud compute instances delete vm-1 --zone z',
                'az vm delete -g g -n v --yes',
                'gsutil rm gs://b/x',
                'fly volumes destroy vol_1',
                'firebase firestore:delete --all-collections',
                'firebase hosting:disable',
                'heroku apps:destroy -a x',
                'gh release delete v1',
                'kubectl delete deployment api',
                'kubectl -n prod delete pods --all',
                'kubectl drain node-2',
                'helm -n x uninstall y',
                'curl -X DELETE https://api.example.com/v1/items/1',
                'gh api -X DELETE repos/a/b',
                'curl https://x/graphql -d \'{"query":"mutation { volumeDelete(id: 1) }"}\'',
            ],
            [
                'aws s3 sync dist s3://b',
                'aws s3 ls',
                'aws ec2 describe-instances',
                'gcloud compute instances list',
                'az group show -n x',
                'gcloud compute instances delete-access-config vm',
                'fly deploy',
                'vercel --prod',
                'heroku logs --tail',
                'gh pr view 3',
                'kubectl delete pod api-7f9',
                'kubectl get pods',
                'kubectl apply -f k.yml',
                'helm upgrade --install x y',
                'curl -X POST https://x',
                "git commit -m 'kubectl delete the old job'",
                'docker rm -f web',
                'npm remove lodash',
            ],
        )


class DockerVolumesTest(Base):
    """Docker volumes."""

    def test_held_and_not_held(self):
        self.check(
            [
                'docker compose down -v',
                'docker-compose -f a.yml down --volumes',
                'docker compose run web echo down; docker compose down -v',
                'docker volume rm pg',
                'docker system prune -af --volumes',
            ],
            [
                'docker compose down',
                'docker compose up -d',
                'docker system prune -f',
                'docker volume ls',
                'docker run -v .:/x img',
                'docker compose run -v ./:/app web pytest -k "tear down"',
                'docker compose run -v ./:/app web echo "shutting down"',
                'docker compose run -v ./:/app web grep -r down /logs',
                'docker compose run -v ./:/app web ip link set eth0 down',
            ],
        )


class DiscardingUncommittedWorkTest(Base):
    """Discarding uncommitted work."""

    def test_held_and_not_held(self):
        self.check(
            [
                'git restore src/a.py',
                'git restore -SW .',
                'git restore --staged --worktree a',
                'git checkout -- a.txt',
                'git checkout .',
                'git checkout --force dev',
                'git switch -f main',
                'git switch --discard-changes x',
                'git stash drop',
                'git worktree remove -f wt',
            ],
            [
                'git restore --staged a.py',
                'git restore -S .',
                'git checkout main',
                'git checkout -b fix/x',
                'git checkout -b x origin/main',
                'git stash',
                'git stash pop',
                'git stash list',
                'git worktree remove wt',
                'git branch -d old',
                'git branch -D old',
                'git checkout ./../x',
            ],
        )


class LongCommandTest(Base):
    """The rules' anchor repeats a bounded number of times: unbounded, a long command took 18 s to check (25 Dec 2026),
    and a hook that runs out of time lets the command through."""

    def test_a_long_run_of_one_letter_in_a_flag_or_a_mode_does_not_make_the_check_slow(self):
        for head, letter in (("rm " * 50 + "-", "r"), ("rm -r " * 50 + "-", "f"), ("chmod " + "-chmod " * 100, "a"),
                             ("chmod " + "-chmod " * 100 + "a+", "w")):
            with self.subTest(head[-12:] + letter):
                cmd = head + letter * (19_000 - len(head)) + "_!"
                start = time.perf_counter()
                risks.classify(cmd)
                self.assertLess(time.perf_counter() - start, 2.0)

    def test_the_same_flags_and_modes_are_still_held(self):
        self.check(["rm -r -f x", "rm -xrv -vfx x", "rm -RF x", "rm -rrff x", "chmod a+w f", "chmod oa=rwx f",
                    "chmod ugo+xwr f", "chmod u=r,go+ww f"],
                   ["rm -r x", "rm -f x", "chmod u+w f", "chmod ug+w f", "chmod a+rx f", "chmod o=r f"])

    def test_words_that_anchor_a_program_do_not_make_the_check_slow(self):
        for unit in ("A=sudo ", "(a=", "xargs A=1 ", "ssh -a ", "timeout 1 env B=2 ", "npx A={ ",
                     "run prisma db push ", "run docker system prune ", "run docker compose down "):
            with self.subTest(unit):
                start = time.perf_counter()
                risks.classify((unit * 20_000)[:20_000])
                self.assertLess(time.perf_counter() - start, 1.0)
