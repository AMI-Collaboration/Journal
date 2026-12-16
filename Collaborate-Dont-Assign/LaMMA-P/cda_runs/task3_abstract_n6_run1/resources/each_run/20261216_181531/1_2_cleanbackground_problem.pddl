(define (problem cleanbackground_problem)
  (:domain robot3)
  (:objects
    robot3 - robot
    backgroundArea - object
    startinglocation - object
  )
  (:init
    at(robot3 startinglocation)
    inaction(robot3)
   )
   (:goal 
     cleaned(backgroundArea)
   )
)