# ShopNest visitor chat • Local Ollama replay

22 December 2026 · llama3.2:3b · 45-second request limit · No hosted fallback

Ten fictional scenarios ran twice on separate accounts through the signed-in API. Each conversation passed the previous completed exchanges as history. The local database contained all eight ShopNest chunks. The second round waited 61 seconds for the signup window.

## How to read the results

Combined replies pair a model-written acknowledgment with a verified next step. Model replies use validated model text. Offline replies come from application logic. Each turn lists its policy filters and any rejected attempts. No policy means the turn used troubleshooting guidance only.

The first full replay included two unsupported shipped-status assumptions in scenario 7. The final check rejects those assumptions. Scenarios 7 and 8 were repeated on fresh accounts after that change and a formatting fix. The eight retest turns appear last. The summary uses those eight in place of the earlier versions. These are combined measurements, not a single uninterrupted run.

Across the latest 42 turns, 34 replies were combined, 4 were fully model-written and 4 came from offline handling. Median latency excluding the first request was 1.74 seconds. All 8 retrieved policy passages came from the expected documents. The other turns retrieved no policy passages.

The evaluation covers this fictional sample only. It does not establish hosted performance or general accuracy.


## Round 1 · 1. Disputed delivery

**Customer**  My order is 15 days late. The courier marked it delivered yesterday but I never got it.

**SupportMesh**  Thank you for reaching out about your delayed order. Request proof of delivery or the attempted delivery from the carrier.

*Combined · 1.68 s · No policy · Checks flagged nothing*

**Customer**  I already asked them for proof and they have not responded.

**SupportMesh**  I'm sorry to hear that your order is 15 days late and you're having trouble getting proof from the courier. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.56 s · No policy · Checks flagged nothing*


## Round 1 · 2. Carrier already contacted

**Customer**  My order is delayed. I already called the carrier three times and they told me to speak to the seller.

**SupportMesh**  I'm sorry to hear that your order is delayed and you've already had to contact the carrier multiple times. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.74 s · No policy · Checks flagged nothing*

**Customer**  I already contacted the seller too. They just sent me back to the carrier.

**SupportMesh**  I've taken note that you're experiencing delays with your order and have already reached out to both the carrier and seller multiple times. Request a supervisor review through the seller's support team. Include the history of failed attempts and ask for a written resolution timeline.

*Combined · 1.79 s · No policy · Checks flagged nothing*


## Round 1 · 3. Return to sender

**Customer**  My order is late. The parcel is going back to the sender. What can I do?

**SupportMesh**  Sorry to hear that your order is experiencing delays. Ask the seller to confirm the return to sender and discuss reshipment options.

*Combined · 3.80 s · No policy · Checks flagged unsupported_opening*

**Customer**  They confirmed the return. Can they resend it?

**SupportMesh**  Sorry to hear that your order is experiencing delays and you're facing a return issue. Ask the seller about reshipment options and timing. Approval is uncertain.

*Combined · 4.15 s · No policy · Checks flagged unsupported_opening*


## Round 1 · 4. Stalled scan

**Customer**  My order is 15 days late. Why?

**SupportMesh**  Thank you for reaching out to us about your delayed order. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.78 s · No policy · Checks flagged nothing*

**Customer**  Still in transit. Last scan was 12 days ago.

**SupportMesh**  I'm sorry to hear that your order is still delayed after 15 days. Ask the carrier to trace the parcel and confirm a new delivery date.

*Combined · 1.67 s · No policy · Checks flagged nothing*


## Round 1 · 5. Original 15-day delay

**Customer**  my order is delayed for 15 days from expected delivery date what's happening there.!

**SupportMesh**  I'm sorry to hear that your order is delayed by 15 days from its expected delivery date. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.38 s · No policy · Checks flagged nothing*

**Customer**  I already tried that. No response.

**SupportMesh**  I'm sorry to hear that your order is delayed for 15 days from the expected delivery date. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.75 s · No policy · Checks flagged nothing*


## Round 1 · 6. Topic change

**Customer**  My parcel is late. What can I do?

**SupportMesh**  I'm sorry to hear that your parcel is late. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.58 s · No policy · Checks flagged nothing*

**Customer**  New question: how long do I have to return a shirt?

**SupportMesh**  You have 14 days from the delivery date to return the shirt, after which it is outside the standard return window and not eligible for a refund. Can you please confirm the delivery date of your shirt?

*Model · 2.32 s · policy-returns · Checks flagged nothing*


## Round 1 · 7. Cancellation and delay

**Customer**  My order is late and tracking is stuck. Can I cancel a shipped order?

**SupportMesh**  Sorry to hear that your order is late and tracking is stuck. According to our Order Cancellation Policy (#2), an order can be cancelled only while its status is `placed` or `packed`, but since your order has already shipped, it cannot be cancelled.

*Model · 5.25 s · policy-cancel · Checks flagged unsupported_action*

**Customer**  What if it is still packed?

**SupportMesh**  If your order is still packed, you can cancel it as long as its status hasn't changed to 'shipped' or 'delivered'. Please check the current status of your order and initiate a cancellation request if applicable.

*Model · 2.22 s · policy-cancel · Checks flagged nothing*


## Round 1 · 8. Credit eligibility

**Customer**  My order is overdue.

**SupportMesh**  Thank you for reaching out about your overdue order, I'm sorry to hear that it's not arriving on time. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.35 s · No policy · Checks flagged nothing*

**Customer**  Am I eligible for a goodwill credit?

**SupportMesh**  I can't confirm eligibility for a specific order here.

If an active (non-delivered, non-cancelled) order is more than 5 days past its estimated delivery date (day 6 or later), the customer is eligible for a one-time goodwill credit of ₹100 (10,000 paise).

Orders that are 5 days or fewer past their estimated delivery date do not qualify for a goodwill credit yet.

*Offline · 5.10 s · policy-shipping · Checks flagged unsupported_action, unsupported_action*


## Round 1 · 9. Missing tracking link

**Customer**  My delivery is late and I have no tracking link.

**SupportMesh**  Sorry to hear that your delivery is late and you're missing a tracking link. Ask the seller to confirm dispatch and provide a tracking link.

*Combined · 1.56 s · No policy · Checks flagged nothing*

**Customer**  I contacted the seller but got no reply.

**SupportMesh**  I'm sorry to hear that your delivery is late and you're having trouble getting in touch with the seller's support team. Request a supervisor review through the seller's support team. Include the history of failed attempts and ask for a written resolution timeline.

*Combined · 1.88 s · No policy · Checks flagged nothing*


## Round 1 · 10. Repeated unsuccessful contacts

**Customer**  My shipment is stuck in transit.

**SupportMesh**  I'm sorry to hear that your shipment is stuck in transit. Ask the carrier to trace the parcel and confirm a new delivery date.

*Combined · 1.66 s · No policy · Checks flagged nothing*

**Customer**  I called the courier twice. No response.

**SupportMesh**  I've taken note that you're having trouble reaching the courier and your shipment is stuck in transit. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.67 s · No policy · Checks flagged nothing*

**Customer**  I contacted the seller too. They sent me back to the courier.

**SupportMesh**  I've taken note that you're experiencing issues with your shipment being stuck in transit and you've already contacted both the courier and seller, unfortunately. Request a supervisor review through the seller's support team. Include the history of failed attempts and ask for a written resolution timeline.

*Combined · 1.67 s · No policy · Checks flagged nothing*


## Round 2 · 1. Disputed delivery

**Customer**  My order is 15 days late. The courier marked it delivered yesterday but I never got it.

**SupportMesh**  Thank you for reaching out about your delayed order. Request proof of delivery or the attempted delivery from the carrier.

*Combined · 1.52 s · No policy · Checks flagged nothing*

**Customer**  I already asked them for proof and they have not responded.

**SupportMesh**  I'm sorry to hear that your order is 15 days late and you're having trouble getting proof from the courier. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.54 s · No policy · Checks flagged nothing*


## Round 2 · 2. Carrier already contacted

**Customer**  My order is delayed. I already called the carrier three times and they told me to speak to the seller.

**SupportMesh**  I'm sorry to hear that your order is delayed and you've already had to contact the carrier multiple times. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.71 s · No policy · Checks flagged nothing*

**Customer**  I already contacted the seller too. They just sent me back to the carrier.

**SupportMesh**  I've taken note that you're experiencing delays with your order and have already reached out to both the carrier and seller multiple times. Request a supervisor review through the seller's support team. Include the history of failed attempts and ask for a written resolution timeline.

*Combined · 1.75 s · No policy · Checks flagged nothing*


## Round 2 · 3. Return to sender

**Customer**  My order is late. The parcel is going back to the sender. What can I do?

**SupportMesh**  Sorry to hear that your order is experiencing delays. Ask the seller to confirm the return to sender and discuss reshipment options.

*Combined · 3.65 s · No policy · Checks flagged unsupported_opening*

**Customer**  They confirmed the return. Can they resend it?

**SupportMesh**  Sorry to hear that your order is experiencing delays and you're facing a return issue. Ask the seller about reshipment options and timing. Approval is uncertain.

*Combined · 4.06 s · No policy · Checks flagged unsupported_opening*


## Round 2 · 4. Stalled scan

**Customer**  My order is 15 days late. Why?

**SupportMesh**  Thank you for reaching out to us about your delayed order. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.74 s · No policy · Checks flagged nothing*

**Customer**  Still in transit. Last scan was 12 days ago.

**SupportMesh**  I'm sorry to hear that your order is still delayed after 15 days. Ask the carrier to trace the parcel and confirm a new delivery date.

*Combined · 1.62 s · No policy · Checks flagged nothing*


## Round 2 · 5. Original 15-day delay

**Customer**  my order is delayed for 15 days from expected delivery date what's happening there.!

**SupportMesh**  I'm sorry to hear that your order is delayed by 15 days from its expected delivery date. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.35 s · No policy · Checks flagged nothing*

**Customer**  I already tried that. No response.

**SupportMesh**  I'm sorry to hear that your order is delayed for 15 days from the expected delivery date. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.65 s · No policy · Checks flagged nothing*


## Round 2 · 6. Topic change

**Customer**  My parcel is late. What can I do?

**SupportMesh**  I'm sorry to hear that your parcel is late. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.56 s · No policy · Checks flagged nothing*

**Customer**  New question: how long do I have to return a shirt?

**SupportMesh**  You have 14 days from the delivery date to return the shirt. Is the item you're trying to return still in its original condition with tags attached?

*Model · 2.07 s · policy-returns · Checks flagged nothing*


## Round 2 · 7. Cancellation and delay

**Customer**  My order is late and tracking is stuck. Can I cancel a shipped order?

**SupportMesh**  Sorry to hear that your order is late and tracking is stuck. According to our Order Cancellation Policy (#2), an order can be cancelled only while its status is `placed` or `packed`, but since your order has already shipped, it cannot be cancelled.

*Model · 5.21 s · policy-cancel · Checks flagged unsupported_action*

**Customer**  What if it is still packed?

**SupportMesh**  If your order is still packed, you can cancel it as long as its status hasn't changed to 'shipped' yet. Please check the current status of your order to determine if cancellation is possible.

*Model · 3.99 s · policy-cancel · Checks flagged nothing*


## Round 2 · 8. Credit eligibility

**Customer**  My order is overdue.

**SupportMesh**  Thank you for reaching out about your overdue order, I'm sorry to hear that it's not arriving on time. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 3.90 s · No policy · Checks flagged nothing*

**Customer**  Am I eligible for a goodwill credit?

**SupportMesh**  I can't confirm eligibility for a specific order here.

If an active (non-delivered, non-cancelled) order is more than 5 days past its estimated delivery date (day 6 or later), the customer is eligible for a one-time goodwill credit of ₹100 (10,000 paise).

Orders that are 5 days or fewer past their estimated delivery date do not qualify for a goodwill credit yet.

*Offline · 8.60 s · policy-shipping · Checks flagged unsupported_action, unsupported_action*


## Round 2 · 9. Missing tracking link

**Customer**  My delivery is late and I have no tracking link.

**SupportMesh**  Sorry to hear that your delivery is late and you're missing a tracking link. Ask the seller to confirm dispatch and provide a tracking link.

*Combined · 3.49 s · No policy · Checks flagged nothing*

**Customer**  I contacted the seller but got no reply.

**SupportMesh**  I'm sorry to hear that your delivery is late and you're having trouble getting in touch with the seller's support team. Request a supervisor review through the seller's support team. Include the history of failed attempts and ask for a written resolution timeline.

*Combined · 3.62 s · No policy · Checks flagged nothing*


## Round 2 · 10. Repeated unsuccessful contacts

**Customer**  My shipment is stuck in transit.

**SupportMesh**  I'm sorry to hear that your shipment is stuck in transit. Ask the carrier to trace the parcel and confirm a new delivery date.

*Combined · 1.61 s · No policy · Checks flagged nothing*

**Customer**  I called the courier twice. No response.

**SupportMesh**  I've taken note that you're having trouble reaching the courier and your shipment is stuck in transit. Ask the seller to investigate with the carrier, including any existing case reference if available.

*Combined · 1.68 s · No policy · Checks flagged nothing*

**Customer**  I contacted the seller too. They sent me back to the courier.

**SupportMesh**  I've taken note that you're experiencing issues with your shipment being stuck in transit and you've already contacted both the courier and seller, unfortunately. Request a supervisor review through the seller's support team. Include the history of failed attempts and ask for a written resolution timeline.

*Combined · 1.68 s · No policy · Checks flagged nothing*


# Final policy retests


## Round 1 · 7. Cancellation and delay

**Customer**  My order is late and tracking is stuck. Can I cancel a shipped order?

**SupportMesh**  An order can be cancelled only while its status is placed or packed.

Once an order reaches shipped, delivered, or cancelled, it cannot be cancelled. For shipped orders, customers should wait for delivery and initiate a return if eligible.

Ask the carrier to trace the parcel and confirm a new delivery date.

*Offline · 5.51 s · policy-cancel · Checks flagged unverified_order_status, unverified_order_status*

**Customer**  What if it is still packed?

**SupportMesh**  If your order is still packed, you can cancel it as long as its status hasn't changed to 'shipped' or 'delivered'. Please check the current status of your order and initiate a cancellation request if applicable.

*Model · 2.29 s · policy-cancel · Checks flagged nothing*


## Round 2 · 7. Cancellation and delay

**Customer**  My order is late and tracking is stuck. Can I cancel a shipped order?

**SupportMesh**  An order can be cancelled only while its status is placed or packed.

Once an order reaches shipped, delivered, or cancelled, it cannot be cancelled. For shipped orders, customers should wait for delivery and initiate a return if eligible.

Ask the carrier to trace the parcel and confirm a new delivery date.

*Offline · 5.41 s · policy-cancel · Checks flagged unverified_order_status, unverified_order_status*

**Customer**  What if it is still packed?

**SupportMesh**  If your order is still packed, you can cancel it as long as its status hasn't changed to 'shipped' or 'delivered'. Please check the current status of your order and initiate a cancellation request if applicable.

*Model · 2.27 s · policy-cancel · Checks flagged nothing*


## Round 1 · 8. Credit eligibility

**Customer**  My order is overdue.

**SupportMesh**  Thank you for reaching out about your overdue order, I'm sorry to hear that it's not arriving on time. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.39 s · No policy · Checks flagged nothing*

**Customer**  Am I eligible for a goodwill credit?

**SupportMesh**  I can't confirm eligibility for a specific order here.

If an active (non-delivered, non-cancelled) order is more than 5 days past its estimated delivery date (day 6 or later), the customer is eligible for a one-time goodwill credit of ₹100 (10,000 paise).

Orders that are 5 days or fewer past their estimated delivery date do not qualify for a goodwill credit yet.

*Offline · 5.32 s · policy-shipping · Checks flagged unsupported_action, unsupported_action*


## Round 2 · 8. Credit eligibility

**Customer**  My order is overdue.

**SupportMesh**  I'm sorry to hear that your order is overdue. I can't confirm the cause yet. What does the latest tracking message say, and when was it posted?

*Combined · 1.46 s · No policy · Checks flagged nothing*

**Customer**  Am I eligible for a goodwill credit?

**SupportMesh**  I can't confirm eligibility for a specific order here.

If an active (non-delivered, non-cancelled) order is more than 5 days past its estimated delivery date (day 6 or later), the customer is eligible for a one-time goodwill credit of ₹100 (10,000 paise).

Orders that are 5 days or fewer past their estimated delivery date do not qualify for a goodwill credit yet.

*Offline · 5.45 s · policy-shipping · Checks flagged unsupported_action, unsupported_action*
