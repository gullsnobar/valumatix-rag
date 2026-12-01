export interface ExampleQuestion {
  topic: 'Leave' | 'Travel' | 'Expenses' | 'Security'
  question: string
}

export const exampleQuestions: ExampleQuestion[] = [
  { topic: 'Leave', question: 'How many annual leave days do employees get?' },
  { topic: 'Travel', question: 'What is the hotel limit per night in Karachi?' },
  { topic: 'Expenses', question: 'Who approves expense claims above PKR 50,000?' },
  { topic: 'Security', question: 'What is the minimum password length?' },
]
