(define (problem check_bathroom_safety_problem) 
(:domain robot2) 
(:objects
   Robot2-Robot 
   Bathroom-object)

(:init
(at Robot2-Bathroom-object) 
(not(inaction? Robot2)))

(:goal(and(safety-checked Bathroom)))
)