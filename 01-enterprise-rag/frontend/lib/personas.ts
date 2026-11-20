export type Persona = {
  id: string;
  label: string;
  department: string;
  roles: string[];
  blurb: string;
  samples: string[];
};

// Personas map to the department/roles the agent uses for ACL-filtered retrieval.
export const PERSONAS: Persona[] = [
  {
    id: "customer",
    label: "Customer",
    department: "customer",
    roles: [],
    blurb: "Public policy documents only",
    samples: [
      "What is the waiting period for pre-existing diseases?",
      "What is the no-claim bonus on the motor policy?",
      "Which treatments are excluded from the health cover?",
    ],
  },
  {
    id: "hr",
    label: "HR",
    department: "hr",
    roles: [],
    blurb: "HR + company-wide policies",
    samples: [
      "How many casual leaves per year?",
      "What is the notice period for resignation?",
    ],
  },
  {
    id: "accounts",
    label: "Accounts",
    department: "accounts",
    roles: [],
    blurb: "Finance + company-wide policies",
    samples: [
      "What is the per-diem limit for domestic travel?",
      "How are reimbursement claims approved?",
    ],
  },
  {
    id: "engineering",
    label: "Engineering",
    department: "engineering",
    roles: [],
    blurb: "Engineering standards + company-wide",
    samples: [
      "What encryption is required for data at rest?",
      "What is the code review policy?",
    ],
  },
  {
    id: "admin",
    label: "Knowledge Admin",
    department: "hr",
    roles: ["kb-admin"],
    blurb: "Full access across every department",
    samples: [
      "Summarize the data retention policy.",
      "Compare leave policy with the contractor policy.",
    ],
  },
];

export const DEFAULT_PERSONA = PERSONAS[0];
