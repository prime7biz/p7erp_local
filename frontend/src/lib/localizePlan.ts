import type { TFunction } from "i18next";
import type { PricingPlan } from "@/data/marketing/pricingPlans";

/**
 * Plan text in the chosen language. English text from `pricingPlans.ts` is the default,
 * so the pre-rendered public HTML stays English; Bangla appears after load when the user switches.
 */
export function localizePlan(plan: PricingPlan, t: TFunction): PricingPlan {
  const base = `pricing.plans.${plan.id}`;
  const features = plan.features.map((f, i) => t(`${base}.f${i}`, { defaultValue: f }));
  return {
    ...plan,
    name: t(`${base}.name`, { defaultValue: plan.name }),
    users: t(`${base}.users`, { defaultValue: plan.users }),
    description: t(`${base}.description`, { defaultValue: plan.description }),
    cta: t(`${base}.cta`, { defaultValue: plan.cta }),
    features,
  };
}
