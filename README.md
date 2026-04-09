# RevAI-Public
An open sourced version of my RevAI slack integration without any company specific details

## Overview
I customized an AI assistant using OpenAI's API to answer specific questions from users only as they pertain to the company knowledge base. I used [Render](https://render.com/) as a low cost middleware to handle the assistant calls based on slack events and message polling. To bring it to slack, I created a slack app with integration into the target users account to both respond as that user, and respond as the bot in channels the user is a part of.  


### Background 
I was tasked to built a custom AI Assistant integration into Slack so that the bot could respond on behalf of a few key team members who fielded a lot of similar questions. The Assistant needed to be message-able in its own channel, while also monitoring DMs to select target users to reply as those users in the DMs if the question was simple enough that the person was not needed. 

## The Design:
### The Assistant: 
At the time of undertaking this project, OpenAI's Assistant API was the best option for an affordable and customizable AI assistant. I was able to pick a low cost model based on my needs, upload company specific knowledge base files to teach the AI about company policy questions and answers, and tweak the instructions to get the AI to fit the role it needed to *without* trying to do too much. 
### The Slack Bot:
To enable the level of access the bot needed to function, I created slack app for a custom slack bot. Once configured and authorized by the target user, the bot can be enabled to monitor DMs sent to the user or any channel that the bot itself is added to. These events once enabled in my slack app can be queried and used as triggers in a python script that has the slack API login credentials for the slack bot as well as the target user. 
### The MiddleWare:
Once both ends were configured, I needed the connective tissue which really defines the functionality of this assistant. After testing it locally with python scripts running on my PC, I settled on [Render](https://render.com/) as a suitable hosting service, as depending on how I configured it all, I could stay on the free tier with a couple workarounds. 

The [Python script's](revai.py) job is to (upon awakening) poll the target users DMs for any new DMs since we last processed requests. In addition, it would monitor the user's account for active DMs or anywhere that a user DMs the bot specifically or mentions it in a channel the bot is in. Once a message has been received, we ensure it is not from a user we don't want to process messaged from (common contacts), and we check the message to see if a reply is needed (i.e. we don't need to respond to "thanks" or the like). Once we have determined the message is valid to process, then we build the message for the assistant out of the raw message and some extra context for the bot. This cuts down on the API tokens for OpenAI we need since only select necessary messages get processed by the AI past the python filter layer. We then process the message back from the AI as well to catch cases where the answer is not useful/relevant, and we format it so the user receiving the message knows they are messaging with a bot. Finally we can publish the message to the appropriate slack channel.  


