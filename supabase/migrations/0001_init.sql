-- Rocketship Jobs: initial schema
-- Public data is readable by anyone (anon key); only the service role (used by the
-- refresh job) can write, because RLS has no insert/update/delete policies.

create table if not exists companies (
  id                    text primary key,            -- primary domain, or a slug when no domain
  crustdata_company_id  bigint unique,
  name                  text not null,
  domain                text,
  one_liner             text,
  description           text,
  founded_year          int,
  industries            text[] default '{}',
  headcount             int,
  growth_6m_pct         numeric,
  latest_round          text,
  latest_round_date     date,
  latest_round_usd      numeric,
  total_raised_usd      numeric,
  investors             text[] default '{}',
  updated_at            timestamptz not null default now()
);

create table if not exists funding_rounds (
  id             bigserial primary key,
  company_id     text not null references companies(id) on delete cascade,
  round_date     date,
  round_type     text,
  amount_usd     numeric,
  lead_investors text,
  unique (company_id, round_date, round_type)
);

create table if not exists headcount_monthly (
  company_id text not null references companies(id) on delete cascade,
  month      date not null,                           -- first day of the month
  employees  int not null,
  primary key (company_id, month)
);

create table if not exists jobs (
  id               bigserial primary key,
  crustdata_job_id bigint unique,
  company_id       text not null references companies(id) on delete cascade,
  title            text not null,
  url              text not null unique,
  city             text,                               -- normalised: Bengaluru, Delhi NCR, ...
  location_raw     text,
  workplace_type   text,
  role_type        text,                               -- Engineering & Data, Product, ...
  posted_at        date,
  first_seen_at    timestamptz not null default now(),
  last_checked_at  timestamptz,
  link_status      text not null default 'unknown' check (link_status in ('open','closed','unknown')),
  is_active        boolean not null default true
);

create index if not exists jobs_company_idx on jobs(company_id);
create index if not exists jobs_active_city_idx on jobs(is_active, city);
create index if not exists companies_round_date_idx on companies(latest_round_date desc);

-- Row Level Security: public read-only
alter table companies         enable row level security;
alter table funding_rounds    enable row level security;
alter table headcount_monthly enable row level security;
alter table jobs              enable row level security;

drop policy if exists "public read companies" on companies;
create policy "public read companies" on companies for select using (true);
drop policy if exists "public read rounds" on funding_rounds;
create policy "public read rounds" on funding_rounds for select using (true);
drop policy if exists "public read headcount" on headcount_monthly;
create policy "public read headcount" on headcount_monthly for select using (true);
drop policy if exists "public read open jobs" on jobs;
create policy "public read open jobs" on jobs for select using (is_active);
