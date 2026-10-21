// =====================================================================
// Supabase Edge Function: stripe-webhook
//
// Stripe calls this URL whenever a payment or subscription changes. It
// keeps each user's `plan` in public.profiles in sync:
//
//   checkout.session.completed      -> plan = 'pro' (links the Stripe customer to the user)
//   customer.subscription.updated   -> 'pro' while active / trialing / past_due, otherwise 'free'
//   customer.subscription.deleted   -> plan = 'free'
//
// The app adds the signed-in user's id to the Stripe Payment Link as
// `client_reference_id`, which is how a payment is matched to a user.
//
// Secrets (Supabase -> Edge Functions -> Secrets):
//   STRIPE_SECRET_KEY       sk_live_... (or sk_test_... while testing)
//   STRIPE_WEBHOOK_SECRET   whsec_...   (shown when you add the webhook in Stripe)
// SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are provided by Supabase automatically.
//
// "Verify JWT" must be OFF for this function: Stripe can't send a Supabase
// login token. Every request is instead checked with Stripe's signature.
// =====================================================================

import Stripe from "npm:stripe@17.7.0";
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

// Stripe is still retrying a failed payment while `past_due`, so access is kept
// until Stripe gives up (the status then becomes `canceled` or `unpaid`).
const PRO_STATUSES = new Set(["active", "trialing", "past_due"]);

type ProfileUpdate = {
  plan?: "pro" | "free";
  stripe_customer_id?: string;
  stripe_subscription_id?: string;
  subscription_status?: string;
};

function makeHandler(env: {
  stripeSecretKey: string;
  webhookSecret: string;
  supabaseUrl: string;
  serviceRoleKey: string;
}) {
  const stripe = new Stripe(env.stripeSecretKey, {
    httpClient: Stripe.createFetchHttpClient(),
  });
  const cryptoProvider = Stripe.createSubtleCryptoProvider();
  const db = createClient(env.supabaseUrl, env.serviceRoleKey, {
    auth: { persistSession: false },
  });

  async function updateProfile(column: "id" | "stripe_customer_id", value: string, fields: ProfileUpdate) {
    const { data, error } = await db.from("profiles").update(fields).eq(column, value).select("id");
    if (error) throw new Error(`profiles update failed: ${error.message}`);
    if (!data || data.length === 0) {
      console.warn(`No profile matched ${column}=${value}`);
    }
  }

  const idOf = (v: unknown): string | undefined =>
    typeof v === "string" ? v : (v as { id?: string } | null)?.id;

  return async function handle(req: Request): Promise<Response> {
    if (req.method !== "POST") {
      return new Response("Method not allowed", { status: 405 });
    }

    const signature = req.headers.get("stripe-signature");
    if (!signature) {
      return new Response("Missing Stripe signature", { status: 400 });
    }

    const body = await req.text();
    let event: Stripe.Event;
    try {
      event = await stripe.webhooks.constructEventAsync(
        body, signature, env.webhookSecret, undefined, cryptoProvider,
      );
    } catch (err) {
      return new Response(`Invalid signature: ${(err as Error).message}`, { status: 400 });
    }

    try {
      switch (event.type) {
        case "checkout.session.completed": {
          const session = event.data.object as Stripe.Checkout.Session;
          if (session.mode !== "subscription") break;
          const userId = session.client_reference_id;
          const customerId = idOf(session.customer);
          if (!userId || !customerId) {
            console.warn(`Checkout ${session.id} has no user id or customer; skipped.`);
            break;
          }
          await updateProfile("id", userId, {
            plan: "pro",
            stripe_customer_id: customerId,
            stripe_subscription_id: idOf(session.subscription),
            subscription_status: "active",
          });
          break;
        }

        case "customer.subscription.updated":
        case "customer.subscription.deleted": {
          const sub = event.data.object as Stripe.Subscription;
          const customerId = idOf(sub.customer);
          if (!customerId) break;
          const status = event.type === "customer.subscription.deleted" ? "canceled" : sub.status;
          await updateProfile("stripe_customer_id", customerId, {
            plan: PRO_STATUSES.has(status) ? "pro" : "free",
            stripe_subscription_id: sub.id,
            subscription_status: status,
          });
          break;
        }

        default:
          // Other events are ignored.
          break;
      }
    } catch (err) {
      console.error(err);
      // 500 makes Stripe retry the event later.
      return new Response("Could not update the user's plan", { status: 500 });
    }

    return new Response(JSON.stringify({ received: true }), {
      headers: { "Content-Type": "application/json" },
    });
  };
}

Deno.serve(
  makeHandler({
    stripeSecretKey: Deno.env.get("STRIPE_SECRET_KEY") ?? "",
    webhookSecret: Deno.env.get("STRIPE_WEBHOOK_SECRET") ?? "",
    supabaseUrl: Deno.env.get("SUPABASE_URL") ?? "",
    serviceRoleKey: Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "",
  }),
);
