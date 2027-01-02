const { expect } = require("@playwright/test");

/**
 * Args:
 *   page: a page that shows a form of Pretix below `/control/` to a person who may create events there.
 *   organizer: the short form of the organizer.
 * Returns:
 *   what the test sells, every refused request failing the test.
 */
async function openShop(page, organizer) {
  const token = await page.locator("input[name='csrfmiddlewaretoken']").first().inputValue();
  const send = async (method, path, body) => {
    const answer = await page.evaluate(
      async (call) => {
        const headers = { "Content-Type": "application/json", "X-CSRFToken": call.token };
        const response = await fetch(call.url, { method: call.method, headers, body: JSON.stringify(call.body) });
        return { status: response.status, text: await response.text() };
      },
      { url: `/api/v1/organizers/${organizer}/${path}`, method, body, token },
    );
    expect(answer.status, `${method} ${path}: ${answer.text.slice(0, 300)}`).toBeLessThan(300);
    return JSON.parse(answer.text);
  };

  async function open(slug) {
    const date = new Date(Date.now() + 30 * 24 * 3600 * 1000).toISOString();
    await send("POST", "events/", { name: { en: `Party ${slug}` }, slug, currency: "EUR", date_from: date, live: false });
    const rule = await send("POST", `events/${slug}/taxrules/`, { name: { en: "VAT" }, rate: "19.00", price_includes_tax: true });
    const item = await send("POST", `events/${slug}/items/`, { name: { en: "Ticket" }, default_price: "23.00", tax_rule: rule.id, category: null });
    const position = { item: item.id, variation: null, price: "23.00" };
    const order = { email: "buyer@example.org", locale: "en", sales_channel: "web", status: "p", payment_provider: "manual", fees: [], force: true };
    return {
      buy: async (count) => (await send("POST", `events/${slug}/orders/`, { ...order, positions: Array(count).fill(position) })).code,
      cancel: (code) => send("POST", `events/${slug}/orders/${code}/mark_canceled/`, { send_email: false }),
    };
  }

  return { open };
}

module.exports = { openShop };
