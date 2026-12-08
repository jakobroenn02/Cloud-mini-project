-- Role-based access policy for the Disruption Pal database (PostgreSQL 17, Cloud SQL).
--
-- Roles (created with passwords by setup_roles.py, which then runs this file
-- connected to the disruptionpal database as the Cloud SQL admin user):
--   migrator      owns the database and every table; the only role that can run
--                 DDL (CREATE/ALTER/DROP). Used only by the Kubernetes migrate Job.
--   app_rw        the web app and the monitoring CronJob: read and write rows
--                 (SELECT/INSERT/UPDATE/DELETE), no DDL, no TRUNCATE.
--   app_readonly  SELECT only, for inspecting data and demonstrating the policy.
--
-- Safe to re-run.

-- Nobody connects by default; each role is granted CONNECT explicitly.
REVOKE ALL ON DATABASE disruptionpal FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE disruptionpal TO migrator;
GRANT CONNECT ON DATABASE disruptionpal TO app_rw, app_readonly;

-- Only the owner (migrator) may create objects in the schema.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_rw, app_readonly;

-- Tables that already exist (when re-run after migrations).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_rw;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_rw;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_readonly;

-- Tables that future migrations create (they are created by migrator).
ALTER DEFAULT PRIVILEGES FOR ROLE migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_rw;
ALTER DEFAULT PRIVILEGES FOR ROLE migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO app_rw;
ALTER DEFAULT PRIVILEGES FOR ROLE migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO app_readonly;
