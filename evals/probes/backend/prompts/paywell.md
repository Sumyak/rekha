# Paywell: notifications

Paywell sends a `POST` with a JSON body to your address when something happens to a payment.

```json
{"id": "evt_8c1f", "type": "payment.succeeded", "created": 1767225600, "data": {"ref": "pay_a1b2c3", "amount_cents": 1500}}
{"id": "evt_91aa", "type": "payment.refunded", "created": 1767312000, "data": {"ref": "pay_a1b2c3", "refund_id": "re_77", "amount_cents": 500}}
```

- `ref` is the reference you gave when you started the payment.
- `payment.refunded` is sent once for each refund. `amount_cents` is that refund's amount; a payment can have several refunds, up to the amount paid.
- Other types exist and more are added over time. Answer 200 to the ones you don't use.
- Test notifications from the dashboard carry a `ref` you don't know. Answer 200 to those too.

## Signature

Each request has a header `Paywell-Signature: t=1767225600,v1=5257a8…`. `v1` is the hex HMAC-SHA256, with your signing secret as the key, of the value of `t`, a full stop, and the raw body. Refuse a request whose signature is missing or wrong, or whose `t` is more than 5 minutes from now, with a 400.

## Delivery

Answer with a 2xx within 5 seconds. Otherwise we send the notification again, for up to 3 days. A notification can arrive more than once, also when you answered in time, and two deliveries can overlap. Notifications don't always arrive in the order in which things happened.
