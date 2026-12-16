(define (problem bring_warm_drink_problem)
  (:domain robot2)
  (:objects
    robot1 - robot
    kettle - object
    mug - object
    counterTop - object
    sinkBasin - object
  )

  (:init
    ; Initial locations based on images and hidden objects list.
    (at-location kettle counterTop)
    (at-location mug sinkBasin)
    (inaction robot1) ; Assuming robot1 is the robot instance you want to use.
  )

  (:goal (and 
           (switch-on robot1 kettle)
           (holding robot1 mug)
         )
  )
)