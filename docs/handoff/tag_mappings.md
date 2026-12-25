# GTM tag mappings (example)

Create these in the GTM web container for the dedicated demo GA4 property. Field
paths match `measurement.field_mappings` in each advertiser config.

## Consent

- Container settings → enable **consent overview**.
- The site sets consent defaults to `denied` and does not load the container until
  the user accepts, so no consent-initialization tag is needed for basic mode.
- GA4 tags: *Additional consent checks* → require `analytics_storage`.

## Data Layer Variables (version 2)

| GTM variable | Data Layer path |
| --- | --- |
| `DLV - ecommerce.transaction_id` | `ecommerce.transaction_id` |
| `DLV - ecommerce.value` | `ecommerce.value` |
| `DLV - ecommerce.tax` | `ecommerce.tax` |
| `DLV - ecommerce.shipping` | `ecommerce.shipping` |
| `DLV - ecommerce.currency` | `ecommerce.currency` |
| `DLV - campaign_context.source` | `campaign_context.source` |
| `DLV - campaign_context.medium` | `campaign_context.medium` |
| `DLV - campaign_context.campaign` | `campaign_context.campaign` |
| `DLV - demo_session_id` | `demo_session_id` |

## Triggers

| Trigger | Type | Condition |
| --- | --- | --- |
| `CE - ecommerce` | Custom Event | Event name matches regex `^(view_item|add_to_cart|begin_checkout|purchase|refund)$` |

Do **not** use a Page View trigger on the confirmation URL for purchase. That is the
classic cause of duplicate purchases on reload.

## Tags

1. **Google tag** (GA4 configuration): measurement ID of the demo property, trigger
   *Initialization – All Pages*.
2. **GA4 Event – ecommerce**: event name `{{Event}}`, *Send Ecommerce data* = on,
   data source *Data Layer*. Event parameters:
   - `demo_session_id` = `{{DLV - demo_session_id}}`
   - `adsignal_campaign_source` = `{{DLV - campaign_context.source}}`
   - `adsignal_campaign_medium` = `{{DLV - campaign_context.medium}}`
   - `adsignal_campaign_name` = `{{DLV - campaign_context.campaign}}`

   Do not name these `campaign_source` / `campaign_medium` / `campaign_name`. GA4 reserves
   those names, converts them to its own campaign fields (`cs`/`cm`/`cn` in the request),
   and they override session attribution instead of arriving as custom parameters.
   Trigger: `CE - ecommerce`.

With *Send Ecommerce data* enabled, GTM reads `transaction_id`, `value`, `tax`,
`shipping`, `currency`, and `items` from the `ecommerce` object directly.

## Common defects and how AdSignal reports them

| Defect in GTM | Rule |
| --- | --- |
| Purchase trigger is a Page View on `/order/*` | ADS-001 DUPLICATE_EMISSION |
| `currency` not populated | ADS-002 INVALID_REVENUE_EVENT |
| Tag reads the display order number | ADS-003 TRANSACTION_ID_MISMATCH |
| Trigger listens for an old event name | ADS-004 MISSING_PURCHASE_TAG |
| UTM read from Page URL on confirmation | ADS-006 CAMPAIGN_CONTEXT_LOST |
| `value` mapped to order total | ADS-007 VALUE_MISMATCH |
