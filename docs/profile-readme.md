# Shree Shashank S

**Data Science and Analytics graduate** interested in **applied AI, full-stack
engineering, machine learning systems and cloud infrastructure**.

I like building complete products rather than isolated notebooks: the model,
the API around it, the user interface, and the infrastructure that runs it —
with the trade-offs documented honestly.

---

## What I'm working with

| Area | Tools and technologies |
|---|---|
| Data science & ML | Python, scikit-learn, pandas, NumPy, TF-IDF, evaluation and model artifacts |
| Applied AI | Intent classification, confidence thresholds, human-in-the-loop review, audit trails for retraining |
| Full-stack engineering | React, TypeScript, Vite, Tailwind CSS, FastAPI, SQLModel, Node.js/Express |
| ML systems | PostgreSQL, Redis + RQ workers, immutable predictions, idempotent jobs, Docker Compose |
| Cloud & infrastructure | AWS (EC2, ECR, EBS, S3, SSM, CloudWatch, ECS Fargate, RDS, ElastiCache), Terraform, GitHub Actions |

---

## Featured projects

### OpsBridge — AI-assisted support operations for a fintech

Smart triage, SLA monitoring and analytics for a fintech support team. Customer
messages arrive from the API or a signed CRM webhook; a classifier predicts the
intent and recommends a priority and owning team. **The model recommends and a
human decides** — low-confidence predictions are flagged rather than applied,
predictions are immutable, and every correction is recorded next to the
original.

- **Repository:** [ShreeshashankS/Opsbridge](https://github.com/ShreeshashankS/Opsbridge)
- **Demo video (2–4 min):** _link — see the walkthrough script in
  [`docs/demo-guide.md`](https://github.com/ShreeshashankS/Opsbridge/blob/main/docs/demo-guide.md)_
- **Highlights:**
  - Intent classifier trained on **BANKING77** (77 banking intents, CC BY 4.0);
    measured test accuracy **89.4%**, macro F1 **0.894**, ~1.3 ms per prediction
  - Immutable predictions + append-only audit trail, SLA risk computed on read
  - FastAPI + PostgreSQL + Redis/RQ worker + React/TypeScript dashboard
  - Node/Express CRM simulator with HMAC-signed, idempotent, retried webhooks
  - Two Terraform deployment paths: single-instance EC2 with ECR/EBS/SSM/CloudWatch
    and a managed ECS Fargate + RDS + ElastiCache stack
  - Tested with pytest, Playwright, Vitest, k6 and a GitHub Actions CI pipeline
- **Demo journey:** login → new ticket via the CRM simulator → AI intent
  prediction → priority recommendation → assign an agent → update status →
  dashboard analytics → application logs in AWS CloudWatch

---

## Currently exploring

- Machine learning systems that age well: monitoring, data drift and offline
  retraining from human corrections
- Practical cloud infrastructure with Terraform and AWS
- Shipping full-stack applications with clean, well-tested code

---

## Get in touch

- GitHub: [@ShreeshashankS](https://github.com/ShreeshashankS)
- _Add your LinkedIn / email here before publishing._
