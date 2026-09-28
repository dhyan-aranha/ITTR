
Contributors (in alphabetical order): Dhyan Aranha, Jérémie Marquès, and Carlos Simpson

# ITTR
Insertable Tensor Representations. This Repo contains two main files:
1) tests: a battery of unit tests using pytest. To run the tests use the command: pytest --cov=ittr --cov-report=term-missing
2) src: Our main source code. Contains four files:
   a) lexer.py : This code is was copied directly from Stephan Schulz's PyRes project.
   b) ittr.py : Contains the code for the ITTR class as well as several helper functions and the unification loop.
   c) saturation.py: Implements a batched version of Robinson's saturation algorithm using ITTR.
   d) ittr_example.py: A test template to run the saturation algorithm. 
