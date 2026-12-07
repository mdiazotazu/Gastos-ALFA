create table public.expenses (
  id bigint generated always as identity primary key,
  responsable text not null default '',
  expense_date date not null,
  amount double precision not null,
  category text not null,
  currency text not null,
  note text not null default '',
  raw_text text not null default '',
  source_type text not null,
  media_path text,
  extracted_text text,
  created_at timestamptz not null default now()
);
create index expenses_expense_date_idx on public.expenses (expense_date);
alter table public.expenses enable row level security;

-- Estado de conversacion por usuario de Telegram (gasto pendiente, modo edicion).
create table public.bot_state (
  user_id bigint primary key,
  data jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);
alter table public.bot_state enable row level security;

-- Sin politicas RLS: solo la secret key (service_role) puede leer o escribir.

create function public.expense_stats()
returns json
language sql
stable
set search_path = ''
as $$
  select json_build_object('count', count(*), 'amount', coalesce(sum(amount), 0))
  from public.expenses
$$;
revoke execute on function public.expense_stats() from public, anon, authenticated;
grant execute on function public.expense_stats() to service_role;
