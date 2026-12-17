/**
 * A corpus of realistic fintech support messages.
 *
 * Phrased the way customers actually write, and close to BANKING77's vocabulary,
 * so the inbound stream exercises the real classifier rather than a toy.
 */
export interface TicketTemplate {
  customerId: string;
  subject: string;
  description: string;
}

const TEMPLATES: ReadonlyArray<Omit<TicketTemplate, "customerId">> = [
  {
    subject: "Card stolen, please block it",
    description:
      "My card was stolen on the bus this morning. Please block it immediately, there are payments I did not make.",
  },
  {
    subject: "Lost my card",
    description: "I have lost my bank card somewhere in my flat. How do I order a replacement?",
  },
  {
    subject: "Payment declined at the till",
    description:
      "My card was declined at the supermarket twice today. I have plenty of money in the account.",
  },
  {
    subject: "Transfer to landlord failed",
    description:
      "I sent 900 to my landlord and the transfer shows as failed but the money has left my account.",
  },
  {
    subject: "Transfer still pending",
    description: "A transfer I made on Monday is still showing as pending. Where has it gone?",
  },
  {
    subject: "Charged twice for the same payment",
    description:
      "There are two identical payments to the same coffee shop on my statement from this morning.",
  },
  {
    subject: "Cash withdrawal I do not recognise",
    description: "There is a withdrawal of 200 on my account from an ATM I have never used.",
  },
  {
    subject: "Top up failed",
    description:
      "I tried to top up my account three times and each one failed, but the money left my bank.",
  },
  {
    subject: "Cannot remember app passcode",
    description: "I forgot my passcode for the app and now I am locked out of my account.",
  },
  {
    subject: "New card not arrived",
    description: "I ordered a replacement card ten days ago and it still has not arrived.",
  },
  {
    subject: "Card does not work in ATM",
    description: "My card will not work in any cash machine, it just returns it.",
  },
  {
    subject: "Need to update my phone number",
    description: "My phone number has changed and I need to update it on my account.",
  },
  {
    subject: "Identity verification keeps failing",
    description:
      "The app will not let me verify my identity. It has rejected my passport photo three times.",
  },
  {
    subject: "What exchange rate are you using",
    description: "What exchange rate are you applying for euros today? The rate on my statement looks low.",
  },
  {
    subject: "Refund not showing",
    description: "A shop refunded me last week and the money is still not in my balance.",
  },
  {
    subject: "How do I add a payee",
    description: "The app will not let me add a new beneficiary, it says it is not allowed.",
  },
  {
    subject: "Question about my top up limit",
    description: "Why is there a limit on how much I can top up each month and can it be raised?",
  },
  {
    subject: "Automatic top up did not run",
    description: "My automatic top up was supposed to run yesterday and it did not.",
  },
  {
    subject: "Want to close my account",
    description: "Please tell me how I can terminate my account and withdraw the remaining balance.",
  },
  {
    subject: "Something is wrong with this card",
    description: "This is urgent, someone has my card details and is spending my money. Fraud.",
  },
];

let counter = 0;

/** Build a ticket from the corpus, rotating through the templates. */
export function nextTicket(): TicketTemplate {
  const template = TEMPLATES[counter % TEMPLATES.length]!;
  counter += 1;

  return {
    customerId: `cust-${1000 + ((counter * 37) % 9000)}`,
    subject: template.subject,
    description: template.description,
  };
}

export function templateCount(): number {
  return TEMPLATES.length;
}
