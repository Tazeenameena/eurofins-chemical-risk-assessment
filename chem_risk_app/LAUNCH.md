# Launch guide — from code to a live app on your own domain

Follow these steps in order. Steps marked **(you)** need your accounts; the
code side is already done in this branch.

Time needed: about 2–3 hours, plus waiting for DNS (up to a few hours).

---

## Step 1 — Create the Supabase project (login + database) (you)

1. Go to <https://supabase.com> → sign up → **New project**.
   - Name: `chem-risk-assessment`
   - Database password: generate one and save it somewhere safe.
   - Region: choose the one closest to your users (e.g. **West EU (Ireland)** for European labs).
2. When the project is ready, open **SQL Editor → New query**, paste the whole
   contents of [`supabase/schema.sql`](supabase/schema.sql), and click **Run**.
   You should see "Success. No rows returned".
3. Open **Project Settings → API** and copy two values:
   - **Project URL** → this is `SUPABASE_URL`
   - **anon / public key** → this is `SUPABASE_ANON_KEY`
   (Never use the `service_role` key in this app.)
4. Open **Authentication → Email Templates → Reset Password** and add this line
   to the message body, then save:
   ```
   Your reset code is: {{ .Token }}
   ```
   (The app's "Forgot password" tab asks users for this 6-digit code.)
5. **Authentication → URL Configuration → Site URL**: set it to your app's web
   address once you have it (Step 4), e.g. `https://app.yourdomain.com`.
6. **Before real customers sign up:** Supabase's built-in email sender only
   allows a few emails per hour. Go to **Project Settings → Authentication →
   SMTP Settings** and connect a real email service (Resend, Brevo or
   SendGrid all have free tiers).

### Test it on your computer

```bash
cd chem_risk_app
cp .env.example .env        # then fill in OPENAI_API_KEY, SUPABASE_URL, SUPABASE_ANON_KEY
pip install -r requirements.txt
streamlit run app_health_saas.py
```

You should now see a **Sign in / Create account** screen. Create an account,
confirm the email, sign in and run one assessment.

---

## Step 2 — How the free trial works

- Every new account gets **3 free AI extractions** (`free_limit` in the
  `profiles` table).
- When they're used up, the app shows "You've used all your free assessments".
- **To upgrade a customer manually** (until online payments are added):
  Supabase → **Table Editor → profiles** → find their email → change `plan`
  from `free` to `pro`. Pro users have no limit.
- To give one user more free tries, change their `free_limit`.
- Users cannot change their own plan or usage — this is enforced inside the
  database, not just in the app.

---

## Step 3 — Deploy to Google Cloud Run (you)

1. Create a Google Cloud account at <https://console.cloud.google.com>, create a
   project (e.g. `chem-risk-app`) and turn on billing.
2. Install the Google Cloud CLI: <https://cloud.google.com/sdk/docs/install>,
   then run:
   ```bash
   gcloud init
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com
   ```
3. Store the OpenAI key as a secret (so it's never in your code):
   ```bash
   printf "sk-your-openai-key" | gcloud secrets create OPENAI_API_KEY --data-file=-
   ```
   Then give Cloud Run permission to read it: Google Cloud console →
   **Secret Manager → OPENAI_API_KEY → Permissions → Grant access** →
   principal `PROJECT_NUMBER-compute@developer.gserviceaccount.com`, role
   **Secret Manager Secret Accessor**.
4. Deploy from the `chem_risk_app` folder:
   ```bash
   cd chem_risk_app
   gcloud run deploy chem-risk-app \
     --source . \
     --region europe-west1 \
     --allow-unauthenticated \
     --session-affinity \
     --timeout 3600 \
     --memory 1Gi \
     --set-secrets OPENAI_API_KEY=OPENAI_API_KEY:latest \
     --set-env-vars SUPABASE_URL=https://YOUR-PROJECT.supabase.co,SUPABASE_ANON_KEY=YOUR-ANON-KEY
   ```
   - `--allow-unauthenticated` is correct: the **app itself** asks people to sign in.
   - `--session-affinity` and `--timeout 3600` keep Streamlit's live
     connection stable.
5. It prints a link like `https://chem-risk-app-xxxxx.europe-west1.run.app`.
   Open it, sign up, and test a full assessment.

To update the live app later, run the same `gcloud run deploy` command again.

---

## Step 4 — Connect your own domain (you)

1. Buy a domain (Namecheap, Cloudflare, GoDaddy, etc.).
2. Verify you own it: `gcloud domains verify yourdomain.com` and follow the
   Google Search Console steps.
3. Map it:
   ```bash
   gcloud beta run domain-mappings create \
     --service chem-risk-app --domain app.yourdomain.com --region europe-west1
   ```
4. The command shows DNS records (usually one `CNAME` to `ghs.googlehosted.com`).
   Add them at your domain registrar.
5. Wait for DNS and the free HTTPS certificate (15 minutes to a few hours).
6. Redeploy with `APP_URL` set, and update Supabase's **Site URL** (Step 1.5):
   ```bash
   gcloud run services update chem-risk-app --region europe-west1 \
     --update-env-vars APP_URL=https://app.yourdomain.com
   ```

> Cloud Run domain mapping is only available in some regions. Check Google's
> "Mapping custom domains" page for the current list before you deploy. If
> your region isn't listed, put Firebase Hosting or a Cloudflare proxy in front
> instead.

---

## Step 5 — Launch checklist

- [ ] `schema.sql` run in Supabase; sign-up, email confirmation, sign-in and password reset all tested on the live URL
- [ ] Two test accounts can't see each other's history
- [ ] Free-trial limit stops a free account after 3 extractions; setting `plan = pro` removes the limit
- [ ] Custom SMTP connected in Supabase
- [ ] Written permission from Eurofins to use their name, logo and HSF25 form in a public product
- [ ] A Privacy Policy and Terms of Service page (needed later for the Play Store and payments too)
- [ ] OpenAI usage limit set at <https://platform.openai.com/settings/organization/limits> so a spike can't run up a large bill
- [ ] Google Cloud budget alert set (Billing → Budgets & alerts)
- [ ] Stripe subscription tested end to end in Test mode, then switched to Live (Step 6)

## Step 6 — Subscriptions with Stripe (you)

How it works: **Upgrade to Pro** in the app opens a Stripe Payment Link
(Stripe's own checkout page — the app never sees card details). When the
payment succeeds, Stripe notifies the `stripe-webhook` function in Supabase,
which sets that user's `plan` to `pro`. If they cancel or stop paying, it sets
it back to `free`. Users manage their subscription in Stripe's customer portal.

Do everything in Stripe's **Test mode** first (toggle at the top of the
Stripe dashboard), then repeat the Stripe parts in Live mode.
Stripe's menu names change from time to time — look for the closest match.

1. **Database** — Supabase → SQL Editor → New query → paste
   [`supabase/stripe.sql`](supabase/stripe.sql) → **Run**.
2. **Product** — Stripe → **Product catalogue → Add product**:
   name `Pro plan`, **Recurring** price (e.g. £X per month).
3. **Payment Link** — Stripe → **Payment Links → New**, pick the Pro price.
   Under **After payment**, choose **Don't show confirmation page → redirect
   to your website** and enter your app's address. Create it and copy the link
   (`https://buy.stripe.com/...`) — this is `STRIPE_PAYMENT_LINK`.
4. **Customer portal** — Stripe → **Settings → Billing → Customer portal**:
   turn it on, allow *cancel subscription*, *update payment method* and
   *invoice history*, then copy the **login link**
   (`https://billing.stripe.com/p/login/...`) — this is `STRIPE_PORTAL_URL`.
5. **Webhook function** — Supabase → **Edge Functions → Deploy a new function
   → Via editor**. Name it exactly `stripe-webhook`, replace the sample code
   with [`supabase/functions/stripe-webhook/index.ts`](supabase/functions/stripe-webhook/index.ts)
   and deploy. Then open the function's settings and turn **Verify JWT** /
   **Enforce JWT verification** **OFF** (Stripe can't log in; every message is
   checked with Stripe's signature instead).
   *(With the Supabase CLI instead: `supabase functions deploy stripe-webhook --no-verify-jwt --project-ref YOUR-PROJECT-REF`.)*
6. **Tell Stripe where to send events** — Stripe → **Developers → Webhooks →
   Add endpoint / destination**:
   - URL: `https://YOUR-PROJECT-REF.supabase.co/functions/v1/stripe-webhook`
   - Events: `checkout.session.completed`, `customer.subscription.updated`,
     `customer.subscription.deleted`

   Save, then copy the **Signing secret** (`whsec_...`).
7. **Function secrets** — Supabase → **Edge Functions → Secrets**, add:
   - `STRIPE_SECRET_KEY` — Stripe → Developers → API keys → **Secret key**
   - `STRIPE_WEBHOOK_SECRET` — the `whsec_...` from step 6
8. **App settings** — add to the app's secrets (Streamlit **Secrets**, or
   Cloud Run environment variables):
   ```toml
   STRIPE_PAYMENT_LINK = "https://buy.stripe.com/..."
   STRIPE_PORTAL_URL = "https://billing.stripe.com/p/login/..."
   ```
9. **Test** (Test mode) with a free account:
   - Settings & info → **Upgrade to Pro** → pay with card `4242 4242 4242 4242`,
     any future date, any CVC.
   - Back in the app, refresh **Settings & info** → it should say **Plan: Pro**.
     (Supabase → Table Editor → profiles also shows `plan = pro` and the Stripe ids.)
   - **Manage subscription** → cancel. Stripe cancels at the end of the paid
     period by default; to test straight away, cancel the subscription
     *immediately* in the Stripe dashboard → the plan returns to **Free**.
   - If nothing changes: Stripe → Developers → Webhooks → your endpoint shows
     each delivery and its response; Supabase → Edge Functions →
     stripe-webhook → **Logs** shows errors.
10. **Go live** — switch Stripe to Live mode and repeat steps 2–4 and 6–8 with
    the live price, links, keys and signing secret (test and live are separate).

Ask your accountant whether you need to charge VAT; Stripe Tax can add it
automatically if so.

---

## Next (after launch)

- **Online payments:** done with Stripe (Step 6). Later: annual pricing, team plans, or a free trial period on the Payment Link.
- **Play Store:** wrap the live site as an Android app (Trusted Web Activity).
