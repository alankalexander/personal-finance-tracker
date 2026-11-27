# personal-finance-tracker
# 💰 Personal Finance Tracker

A web app that helps you keep track of your money. Create an account, record what you spend and earn, and see where your money goes.

![Dashboard](docs/dashboard.png)

## What You Can Do

- **Track expenses:** add expenses with a category, date and optional receipt photo. Edit, delete, filter and sort them.
- **Set a monthly budget:** see how much you've used and how much is left, with a warning if you go over.
- **See charts:** the dashboard shows total spending, this month's spending, a monthly trend line chart and a category pie chart.
- **Read monthly summaries:** pick any month to see income, spending, net, a category breakdown and your top 5 expenses.
- **Record income:** add salary or other earnings so the summary shows what you saved.
- **Automate regular payments:** set up recurring expenses like rent or subscriptions, and they are added each month.
- **Save for goals:** create a goal, add savings over time and watch the progress bar fill.
- **Export your data:** download all expenses as a CSV file.
- **Manage your account:** sign up, log in, log out and reset your password.

## How It Works

- **Accounts:** every user has their own login and can only see their own data.
- **Backend:** Python with Flask handles the logic, accounts and database.
- **Database:** SQLite on your computer, PostgreSQL when deployed online.
- **Frontend:** HTML pages styled with Tailwind CSS, with charts drawn by Chart.js.

## Who It's For

- Individuals who want to see where their money goes
- Students managing pocket money or allowances
- Freelancers and small business owners who need quick monthly summaries

## Tech Stack

Python, Flask, SQLAlchemy, Flask-Login, Flask-WTF, Tailwind CSS, Chart.js

## Run Locally

```bash
git clone https://github.com/YOUR-USERNAME/personal-finance-tracker.git
cd personal-finance-tracker
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file in the project root:

`
```

Start the app:

```bash
python app.py
```

Open http://127.0.0.1:5000, create an account and start tracking.

## Deploy

Set `SECRET_KEY` and `DATABASE_URL` (a PostgreSQL URL) as environment variables, then deploy to Vercel or Render. Receipt uploads are temporary on these hosts, so use cloud storage if you need them to persist.

## License

MIT
